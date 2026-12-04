
CREATE VIEW v_student_transcript AS
SELECT s.student_id, s.first_name, s.last_name, c.course_code, c.credits,
       sec.year, sec.semester, e.grade
FROM enrollments e
JOIN students s ON s.student_id = e.student_id
JOIN sections sec ON sec.section_id = e.section_id
JOIN courses c ON c.course_id = sec.course_id
WHERE e.enrollment_status = 'completed';


EXPLAIN ANALYZE SELECT * FROM enrollments WHERE section_id = 5;   
CREATE INDEX idx_enrollments_section ON enrollments(section_id);
EXPLAIN ANALYZE SELECT * FROM enrollments WHERE section_id = 5;  


CREATE OR REPLACE FUNCTION get_student_gpa(p_student_id INT)
RETURNS NUMERIC AS $$
DECLARE result NUMERIC;
BEGIN
    SELECT ROUND(SUM(c.credits * CASE e.grade
        WHEN 'A' THEN 4.0 WHEN 'A-' THEN 3.67 WHEN 'B+' THEN 3.33 WHEN 'B' THEN 3.0
        WHEN 'B-' THEN 2.67 WHEN 'C+' THEN 2.33 WHEN 'C' THEN 2.0 WHEN 'C-' THEN 1.67
        WHEN 'D+' THEN 1.33 WHEN 'D' THEN 1.0 ELSE 0 END) / NULLIF(SUM(c.credits),0), 2)
    INTO result
    FROM enrollments e
    JOIN sections sec ON sec.section_id = e.section_id
    JOIN courses c ON c.course_id = sec.course_id
    WHERE e.student_id = p_student_id AND e.enrollment_status = 'completed';
    RETURN result;
END; $$ LANGUAGE plpgsql;

SELECT get_student_gpa(2);


CREATE OR REPLACE FUNCTION check_section_capacity() RETURNS TRIGGER AS $$
BEGIN
    IF NEW.enrollment_status = 'registered' AND
       (SELECT COUNT(*) FROM enrollments
        WHERE section_id = NEW.section_id AND enrollment_status = 'registered')
       >= (SELECT capacity FROM sections WHERE section_id = NEW.section_id) THEN
        RAISE EXCEPTION 'Section % is full', NEW.section_id;
    END IF;
    RETURN NEW;
END; $$ LANGUAGE plpgsql;

CREATE TRIGGER trg_check_capacity
BEFORE INSERT ON enrollments
FOR EACH ROW EXECUTE FUNCTION check_section_capacity();