"""Personal tasks. All service-role queries are scoped to the verified caller."""
from uuid import UUID, NAMESPACE_URL, uuid5

from flask import Blueprint, current_app, g, jsonify, request

from auth import require_auth
from supabase_client import get_supabase_admin

bp = Blueprint('tasks', __name__, url_prefix='/api/tasks')
COLUMNS = 'task_id,title,meta,completed,created_at,updated_at'


@bp.after_request
def no_cache(response):
    response.headers['Cache-Control'] = 'no-store'
    return response


def _table():
    return get_supabase_admin().table('tasks')


def _failure():
    current_app.logger.exception('Task operation failed')
    return jsonify(error='Unable to save or load tasks. Please try again.'), 502


def _fields(body, create=False):
    if not isinstance(body, dict) or not body or set(body) - {'title', 'meta', 'completed'}:
        raise ValueError('Provide only title, meta, or completed.')
    if create and 'title' not in body:
        raise ValueError('Title is required.')
    result = {}
    for name in ('title', 'meta'):
        if name in body:
            value = body[name]
            if not isinstance(value, str) or len(value) > 500:
                raise ValueError(f'{name} must be text of at most 500 characters.')
            value = value.strip()
            if name == 'title' and not value:
                raise ValueError('Title cannot be empty.')
            result[name] = value
    if 'completed' in body:
        if type(body['completed']) is not bool:
            raise ValueError('completed must be true or false.')
        result['completed'] = body['completed']
    return result


def _public(row):
    return {key: row.get(key) for key in COLUMNS.split(',')}


@bp.get('')
@require_auth
def list_tasks():
    try:
        limit = int(request.args.get('limit', '100'))
        offset = int(request.args.get('offset', '0'))
        if not 1 <= limit <= 100 or offset < 0:
            raise ValueError
    except ValueError:
        return jsonify(error='Use limit 1-100 and offset >= 0.'), 400
    try:
        rows = (_table().select(COLUMNS).eq('user_id', g.user_id)
                .order('created_at').order('task_id')
                .range(offset, offset + limit).execute().data)
        return jsonify(tasks=[_public(r) for r in rows[:limit]], has_more=len(rows) > limit)
    except Exception:
        return _failure()


@bp.post('')
@require_auth
def create_task():
    try:
        fields = _fields(request.get_json(silent=True), create=True)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    try:
        rows = _table().insert({**fields, 'user_id': g.user_id}).execute().data
        return jsonify(task=_public(rows[0])), 201
    except Exception:
        return _failure()


@bp.patch('/<task_id>')
@bp.delete('/<task_id>')
@require_auth
def change_task(task_id):
    try:
        task_id = str(UUID(task_id))
        fields = _fields(request.get_json(silent=True)) if request.method == 'PATCH' else None
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    try:
        query = _table().update(fields) if fields is not None else _table().delete()
        rows = query.eq('user_id', g.user_id).eq('task_id', task_id).execute().data
        if not rows:
            return jsonify(error='Task not found'), 404
        if fields is None:
            return '', 204
        return jsonify(task=_public(rows[0]))
    except Exception:
        return _failure()


@bp.post('/import')
@require_auth
def import_tasks():
    """Explicit import of old browser tasks; retries never overwrite account data."""
    body = request.get_json(silent=True)
    try:
        if not isinstance(body, dict) or set(body) != {'tasks'}:
            raise ValueError('Provide a tasks list.')
        tasks = body['tasks']
        if not isinstance(tasks, list) or not 1 <= len(tasks) <= 500:
            raise ValueError('Import between 1 and 500 tasks at a time.')
        rows = []
        ids = set()
        for task in tasks:
            if not isinstance(task, dict) or set(task) != {'id', 't', 'meta', 'done'}:
                raise ValueError('Invalid browser task.')
            legacy_id = task['id']
            if not isinstance(legacy_id, str) or not 1 <= len(legacy_id) <= 200 or legacy_id in ids:
                raise ValueError('Task IDs must be unique nonempty strings of at most 200 characters.')
            ids.add(legacy_id)
            fields = _fields({'title': task['t'], 'meta': task['meta'], 'completed': task['done']}, create=True)
            # Namespace by verified account, never a user ID supplied by the client.
            task_id = str(uuid5(NAMESPACE_URL, f'personal-tasks:{g.user_id}:{legacy_id}'))
            rows.append({**fields, 'task_id': task_id, 'user_id': g.user_id})
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    try:
        _table().upsert(rows, on_conflict='task_id', ignore_duplicates=True).execute()
        return '', 204
    except Exception:
        return _failure()
