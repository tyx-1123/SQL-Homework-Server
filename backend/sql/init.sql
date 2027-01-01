-- 业务库初始化：先创建数据库，再启动后端自动建表。
-- 执行：mysql -u root -p < backend/sql/init.sql

CREATE DATABASE IF NOT EXISTS sql_homework
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

-- 业务后端与学生 SQL 执行器使用不同账号和数据库：
CREATE DATABASE IF NOT EXISTS sqlhw_students
  CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
-- CREATE USER 'sqlhw_app'@'localhost' IDENTIFIED BY 'replace-with-app-password';
-- GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, INDEX, REFERENCES
--   ON sql_homework.* TO 'sqlhw_app'@'localhost';
-- CREATE USER 'sqlhw_exec'@'localhost' IDENTIFIED BY 'replace-with-executor-password';
-- 执行器需要创建和删除临时预览数据库；勿授予业务库权限。
-- GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, DROP, ALTER, INDEX, REFERENCES
--   ON `sqlhw\_students%`.* TO 'sqlhw_exec'@'localhost';
-- FLUSH PRIVILEGES;

-- 学生可使用教师提供的班级邀请码注册，也可由教师导入。手动创建未分班账户示例（请替换真实密码哈希后再使用）：
-- INSERT INTO users (id, account, name, role, student_no, password_hash, created_at)
-- VALUES (REPLACE(UUID(), '-', ''), '2023010101', '张同学', 'student', '2023010101', '<password_hash>', NOW());
