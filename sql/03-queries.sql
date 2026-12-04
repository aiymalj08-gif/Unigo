SELECT 'students', COUNT(*) FROM students UNION ALL
SELECT 'courses', COUNT(*) FROM courses UNION ALL
SELECT 'instructors', COUNT(*) FROM instructors UNION ALL
SELECT 'sections', COUNT(*) FROM sections UNION ALL
SELECT 'enrollments', COUNT(*) FROM enrollments;