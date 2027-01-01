-- Runs only on first initialization of the standalone student MySQL instance.
GRANT CREATE USER ON *.* TO 'sqlhw_exec'@'%';
GRANT CREATE, DROP, ALTER ON `sqlhw\_students\_%`.* TO 'sqlhw_exec'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, INDEX, REFERENCES
  ON `sqlhw\_students\_%`.* TO 'sqlhw_exec'@'%' WITH GRANT OPTION;
