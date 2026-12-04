
SELECT s.first_name, s.last_name, c.course_code, c.course_name,
       sec.semester, sec.year, i.last_name AS instructor, e.enrollment_status, e.grade
FROM enrollments e
JOIN students s     ON s.student_id = e.student_id
JOIN sections sec   ON sec.section_id = e.section_id
JOIN courses c      ON c.course_id = sec.course_id
LEFT JOIN instructors i ON i.instructor_id = sec.instructor_id
WHERE s.student_id = 1
ORDER BY sec.year, sec.semester;


SELECT c.course_code, c.course_name, COUNT(e.enrollment_id) AS total_enrolled
FROM courses c
JOIN sections sec ON sec.course_id = c.course_id
JOIN enrollments e ON e.section_id = sec.section_id
WHERE e.enrollment_status <> 'dropped'
GROUP BY c.course_id, c.course_code, c.course_name
HAVING COUNT(e.enrollment_id) >= 5
ORDER BY total_enrolled DESC
LIMIT 10;


SELECT i.instructor_id, i.first_name, i.last_name, d.department_name,
       COUNT(DISTINCT sec.section_id) AS sections_taught,
       COUNT(e.enrollment_id) AS total_students
FROM instructors i
JOIN departments d ON d.department_id = i.department_id
LEFT JOIN sections sec ON sec.instructor_id = i.instructor_id
LEFT JOIN enrollments e ON e.section_id = sec.section_id
GROUP BY i.instructor_id, i.first_name, i.last_name, d.department_name
ORDER BY total_students DESC;