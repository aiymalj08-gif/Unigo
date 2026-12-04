DROP TABLE IF EXISTS enrollments, sections, students, courses, instructors, departments CASCADE;

CREATE TABLE departments (
    department_id SERIAL PRIMARY KEY,
    department_name VARCHAR(100) NOT NULL UNIQUE,
    office_code VARCHAR(20) NOT NULL
);

CREATE TABLE instructors (
    instructor_id SERIAL PRIMARY KEY,
    first_name VARCHAR(50) NOT NULL,
    last_name VARCHAR(50) NOT NULL,
    email VARCHAR(100) NOT NULL UNIQUE,
    department_id INT NOT NULL,
    CONSTRAINT fk_instructor_department FOREIGN KEY (department_id)
     REFERENCES departments(department_id) ON DELETE CASCADE
);


CREATE TABLE courses (
    course_id SERIAL PRIMARY KEY,
    course_code VARCHAR(20) NOT NULL UNIQUE,
    course_name VARCHAR(150) NOT NULL,
    credits INT NOT NULL CHECK (credits > 0),
    department_id INT NOT NULL,
    CONSTRAINT fk_course_department FOREIGN KEY (department_id)
     REFERENCES departments(department_id) ON DELETE CASCADE
); 


CREATE TABLE students (
    student_id SERIAL PRIMARY KEY,
    first_name VARCHAR(50) NOT NULL,
    last_name VARCHAR(50) NOT NULL,
    email VARCHAR(100) NOT NULL UNIQUE,
    enrollment_year INT NOT NULL CHECK (enrollment_year >= 2000),
    department_id INT NOT NULL,
    CONSTRAINT fk_student_department FOREIGN KEY (department_id)
     REFERENCES departments(department_id) ON DELETE CASCADE
);


CREATE TABLE sections (
    section_id SERIAL PRIMARY KEY,
    year INT NOT NULL,
    semester VARCHAR(10) NOT NULL CHECK (semester IN ('Fall', 'Spring', 'Summer')),
    room_number VARCHAR(20) NOT NULL,
    course_id INT NOT NULL,
    instructor_id INT,
    capacity INT not null default 30 check (capacity > 0),
    CONSTRAINT fk_section_course FOREIGN KEY (course_id)
     REFERENCES courses(course_id) ON DELETE CASCADE,
    CONSTRAINT fk_section_instructor FOREIGN KEY (instructor_id)
     REFERENCES instructors(instructor_id) ON DELETE SET NULL
   
);


CREATE TABLE enrollments (
    enrollment_id SERIAL PRIMARY KEY,
    enrollment_date DATE NOT NULL DEFAULT CURRENT_DATE CHECK (enrollment_date <= CURRENT_DATE),
    enrollment_status VARCHAR(20) NOT NULL DEFAULT 'registered' CHECK (enrollment_status IN ('registered', 'completed', 'dropped')),
    grade VARCHAR(2) CHECK (grade IS NULL OR grade IN ('A','A-','B+','B','B-','C+','C','C-','D+','D','F')),
    student_id INT NOT NULL,
    section_id INT NOT NULL,
    CONSTRAINT fk_enrollment_student FOREIGN KEY (student_id)
     REFERENCES students(student_id) ON DELETE CASCADE,
    CONSTRAINT fk_enrollment_section FOREIGN KEY (section_id)
     REFERENCES sections(section_id) ON DELETE cascade,
    UNIQUE (student_id, section_id)
);