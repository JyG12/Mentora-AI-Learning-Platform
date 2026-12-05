"""Private notification inbox. Creation is reserved for backend event producers."""

from datetime import datetime, timezone
from uuid import UUID

from flask import Blueprint, current_app, g, jsonify, request

from auth import require_auth
from supabase_client import get_supabase_admin

bp = Blueprint('notifications', __name__, url_prefix='/api/notifications')
COLUMNS = 'notification_id,module_id,title,message,type,read_at,created_at'


@bp.after_request
def private_response(response):
    response.headers['Cache-Control'] = 'no-store'
    return response


def _owned():
    # The service role bypasses RLS: never take user_id from the request.
    return get_supabase_admin().table('notifications')


def _failure():
    current_app.logger.exception('Notification operation failed')
    return jsonify(error='Unable to access notifications. Please try again.'), 502


@bp.get('')
@require_auth
def list_notifications():
    try:
        limit = int(request.args.get('limit', '50'))
        offset = int(request.args.get('offset', '0'))
        if not 1 <= limit <= 100 or offset < 0:
            raise ValueError
        unread = request.args.get('unread', 'false')
        if unread not in ('true', 'false'):
            raise ValueError
    except ValueError:
        return jsonify(error='Use limit 1-100, offset >= 0, and unread true or false.'), 400
    try:
        query = _owned().select(COLUMNS).eq('user_id', g.user_id)
        if unread == 'true':
            query = query.is_('read_at', 'null')
        rows = (query.order('created_at', desc=True)
                .order('notification_id', desc=True)
                .range(offset, offset + limit).execute().data)
        return jsonify(notifications=rows[:limit], has_more=len(rows) > limit)
    except Exception:
        return _failure()


@bp.patch('/read-all')
@require_auth
def mark_all_read():
    try:
        (_owned().update({'read_at': datetime.now(timezone.utc).isoformat()})
         .eq('user_id', g.user_id).is_('read_at', 'null').execute())
        return '', 204
    except Exception:
        return _failure()


def _id(value):
    try:
        return str(UUID(value))
    except ValueError:
        return None


@bp.patch('/<notification_id>/read')
@require_auth
def mark_read(notification_id):
    notification_id = _id(notification_id)
    if notification_id is None:
        return jsonify(error='Invalid notification ID'), 400
    try:
        (_owned().update({'read_at': datetime.now(timezone.utc).isoformat()})
         .eq('user_id', g.user_id).eq('notification_id', notification_id)
         .is_('read_at', 'null').execute())
        rows = (_owned().select(COLUMNS).eq('user_id', g.user_id)
                .eq('notification_id', notification_id).execute().data)
        if not rows:
            return jsonify(error='Notification not found'), 404
        return jsonify(notification=rows[0])
    except Exception:
        return _failure()


@bp.delete('/<notification_id>')
@require_auth
def dismiss(notification_id):
    notification_id = _id(notification_id)
    if notification_id is None:
        return jsonify(error='Invalid notification ID'), 400
    try:
        rows = (_owned().delete().eq('user_id', g.user_id)
                .eq('notification_id', notification_id).execute().data)
        if not rows:
            return jsonify(error='Notification not found'), 404
        return '', 204
    except Exception:
        return _failure()
