CREATE TABLE dictionary_video_progress_v1 (
 student_id INTEGER NOT NULL REFERENCES students(id),
 video_id TEXT NOT NULL,
 video_sha256 TEXT NOT NULL CHECK(length(video_sha256)=64),
 completed_at TEXT NOT NULL,
 PRIMARY KEY(student_id,video_id,video_sha256)
);
