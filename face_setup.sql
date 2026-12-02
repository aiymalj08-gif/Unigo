-- Face ID: two columns on users. Safe to run more than once.
ALTER TABLE users ADD COLUMN IF NOT EXISTS face_encoding    bytea;        -- 128 numbers, never the photo
ALTER TABLE users ADD COLUMN IF NOT EXISTS face_enrolled_at timestamptz;
