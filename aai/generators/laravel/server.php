<?php

// For a trial on one computer: php -S 127.0.0.1:8000 -t public server.php. A real server is described in docs/DEPLOYMENT.md.
$path = (string) parse_url($_SERVER['REQUEST_URI'], PHP_URL_PATH);
if ($path !== '/' && is_file(__DIR__ . '/public' . $path) && !str_ends_with($path, '.php')) {
    return false;
}
require __DIR__ . '/public/index.php';
