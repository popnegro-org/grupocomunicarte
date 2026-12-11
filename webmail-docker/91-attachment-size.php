<?php
/**
 * Roundcube message-size limit for 10 MB raw attachments.
 *
 * Base64 encoding increases attachment size by roughly one third; 14M
 * therefore leaves room for a 10 MB raw file plus message overhead.
 * The PHP upload limits are configured separately in 90-upload-limits.ini.
 */
$config['max_message_size'] = '14M';
