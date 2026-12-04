INSERT INTO departments (department_name, office_code) VALUES
('Computer Science','A-101'),('Mathematics','A-202'),('Physics','B-110'),
('Economics','C-305'),('Business Administration','C-210'),
('Electrical Engineering','B-220'),('Law','D-101'),('Chemistry','B-315');

INSERT INTO instructors (first_name, last_name, email, department_id)
SELECT (ARRAY['Aigerim','Nurlan','Dana','Arman','Madina','Timur','Aliya','Yerlan','Saule','Bauyrzhan'])[1 + g % 10],
       (ARRAY['Akhmetov','Serikova','Nurgaliyev','Bekova','Omarov','Kassymova','Zhaksylykov'])[1 + g % 7],
       'instructor' || g || '@kbtu.kz',
       ((g - 1) % 8) + 1
FROM generate_series(1, 50) g;

INSERT INTO courses (course_code, course_name, credits, department_id)
SELECT 'CRS' || (1000 + g),
       (ARRAY['Introduction to','Advanced','Applied','Fundamentals of'])[1 + g % 4] || ' ' ||
       (ARRAY['Databases','Algorithms','Calculus','Statistics','Mechanics','Accounting','Circuits','Contract Law'])[1 + g % 8],
       (ARRAY[2,3,4,5])[1 + g % 4],
       ((g - 1) % 8) + 1
FROM generate_series(1, 60) g;

INSERT INTO students (first_name, last_name, email, enrollment_year, department_id)
SELECT (ARRAY['Alikhan','Aruzhan','Dias','Amina','Nursultan','Kamila','Ruslan','Zarina','Miras','Aidana'])[1 + g % 10],
       (ARRAY['Sadykov','Tulegenova','Kenzhebayev','Mukhametova','Abdrakhmanov','Ospanova','Zhumabekov'])[1 + g % 7],
       'student' || g || '@kbtu.kz',
       2022 + (g % 5),
       ((g - 1) % 8) + 1
FROM generate_series(1, 200) g;

INSERT INTO sections (year, semester, room_number, course_id, instructor_id, capacity)
SELECT 2025 + (g % 2),
       (ARRAY['Fall','Spring'])[1 + g % 2],
       'R-' || (100 + g % 40),
       ((g - 1) % 60) + 1,
       ((g - 1) % 50) + 1,
       30
FROM generate_series(1, 80) g;

INSERT INTO enrollments (enrollment_date, enrollment_status, grade, student_id, section_id)
SELECT CURRENT_DATE - (g % 300),
       CASE g % 5 WHEN 0 THEN 'registered' WHEN 1 THEN 'dropped' ELSE 'completed' END,
       CASE WHEN g % 5 IN (0,1) THEN NULL
            ELSE (ARRAY['A','A-','B+','B','B-','C+','C','C-','D+','D','F'])[1 + g % 11] END,
       ((g - 1) % 200) + 1,
       ((g * 7) % 80) + 1
FROM generate_series(1, 400) g;