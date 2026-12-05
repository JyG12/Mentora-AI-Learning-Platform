-- Type-specific detail tables for module content.
-- Each row in a detail table extends exactly one module_contents row of the
-- matching content_type; the composite FK + check constraint enforce that a
-- "tutorials" row can only attach to a content row typed 'tutorial', etc.

alter table module_contents
  add constraint module_contents_id_type_key unique (content_id, content_type);

-- Lecture notes: weekly slide decks / notes per module.
create table lecture_notes (
  content_id     uuid primary key,
  content_type   content_type not null default 'lecture_notes'
                 check (content_type = 'lecture_notes'),
  lecture_number int check (lecture_number > 0),
  topics         text[] not null default '{}',
  summary        text,
  slides_url     text,
  foreign key (content_id, content_type)
    references module_contents (content_id, content_type) on delete cascade
);

-- Tutorials: weekly question sets, with separate question/solution files.
create table tutorials (
  content_id        uuid primary key,
  content_type      content_type not null default 'tutorial'
                    check (content_type = 'tutorial'),
  tutorial_number   int check (tutorial_number > 0),
  questions_url     text,
  solutions_url     text,
  due_date          date,
  completed         boolean not null default false,
  foreign key (content_id, content_type)
    references module_contents (content_id, content_type) on delete cascade
);

-- Quizzes: graded weekly/periodic assessments.
create table quizzes (
  content_id       uuid primary key,
  content_type     content_type not null default 'quiz'
                   check (content_type = 'quiz'),
  quiz_number      int check (quiz_number > 0),
  quiz_date        date,
  duration_minutes int check (duration_minutes > 0),
  weight_percent   numeric(5,2) check (weight_percent >= 0 and weight_percent <= 100),
  max_score        numeric(7,2) check (max_score > 0),
  score            numeric(7,2) check (score >= 0),
  topics_covered   text[] not null default '{}',
  foreign key (content_id, content_type)
    references module_contents (content_id, content_type) on delete cascade
);

-- Exams: covers both midterms and finals (content_type distinguishes them).
create table exams (
  content_id       uuid primary key,
  content_type     content_type not null
                   check (content_type in ('midterm', 'final')),
  exam_date        date,
  start_time       time,
  venue            text,
  duration_minutes int check (duration_minutes > 0),
  weight_percent   numeric(5,2) check (weight_percent >= 0 and weight_percent <= 100),
  max_score        numeric(7,2) check (max_score > 0),
  score            numeric(7,2) check (score >= 0),
  topics_covered   text[] not null default '{}',
  past_paper_urls  text[] not null default '{}',
  foreign key (content_id, content_type)
    references module_contents (content_id, content_type) on delete cascade
);

create index tutorials_due_date_idx on tutorials (due_date);
create index quizzes_quiz_date_idx on quizzes (quiz_date);
create index exams_exam_date_idx on exams (exam_date);
