# pack.sh issues

1. `./pack.sh "/home/sam/My Files" /backups` fails with "tar: /home/sam/My: Cannot stat". Folders with
   spaces in their names should work.
2. When the source folder does not exist, pack.sh still writes a checksum file and exits with status 0, so
   the nightly job reports success. It should exit with a non-zero status and leave nothing behind in
   the output folder.
