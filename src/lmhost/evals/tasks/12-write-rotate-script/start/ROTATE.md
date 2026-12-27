# rotate.sh

`rotate.sh DIR KEEP` removes old backups from DIR.

- A backup is a regular file in DIR (not in subfolders) whose name ends in `.tar.gz`.
- The KEEP backups with the newest modification times stay; all older backups are deleted.
- Other files in DIR are never touched.
- File names can contain spaces.
- Each deleted file's name (without the folder) is printed on its own line, oldest first.
- With a wrong number of arguments, a DIR that is not a folder, or a KEEP that is not a whole number of at
  least 1, the script prints a usage line to stderr, deletes nothing and exits with status 2.
