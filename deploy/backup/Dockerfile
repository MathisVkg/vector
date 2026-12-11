# vector's backup service (TASK-020): the same major as the database, so pg_dump matches.
FROM postgres:16
COPY deploy/backup/backup.sh /usr/local/bin/backup.sh
# (a Windows checkout may have CRLF line endings)
RUN sed -i 's/\r$//' /usr/local/bin/backup.sh && chmod 755 /usr/local/bin/backup.sh
ENTRYPOINT ["/usr/local/bin/backup.sh"]
CMD ["loop"]
