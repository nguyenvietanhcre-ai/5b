-- Per-child acknowledgement; schedules and grades remain the source of truth.
CREATE TABLE learning_notice_reads (
 student_id INTEGER NOT NULL REFERENCES students(id),
 notice_key TEXT NOT NULL,
 read_at TEXT NOT NULL,
 PRIMARY KEY(student_id,notice_key)
);
