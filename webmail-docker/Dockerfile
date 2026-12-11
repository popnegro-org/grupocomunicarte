FROM roundcube/roundcubemail:latest

# Inject SMTP2GO credentials into Roundcube's effective configuration.
# Credentials remain environment variables and are never committed to Git.
COPY 90-smtp2go.php /var/roundcube/config/90-smtp2go.php

# Allow 10 MB raw attachments; PHP and Roundcube limits must both be raised.
COPY 90-upload-limits.ini /usr/local/etc/php/conf.d/zzz-roundcube-upload.ini
COPY 91-attachment-size.php /var/roundcube/config/91-attachment-size.php
