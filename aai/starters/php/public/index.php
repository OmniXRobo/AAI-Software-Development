<?php
declare(strict_types=1);

// Every request comes here. Try it with: php -S 127.0.0.1:8000 -t public public/index.php
use AaiSecurity\Sessions;
use App\{App, Database};

require dirname(__DIR__) . '/src/autoload.php';

$path = (string) parse_url($_SERVER['REQUEST_URI'], PHP_URL_PATH);
header("Content-Security-Policy: default-src 'self'; img-src 'self' data:");
header('X-Content-Type-Options: nosniff');
$files = ['/' => ['index.html', 'text/html'], '/app.js' => ['app.js', 'text/javascript'], '/style.css' => ['style.css', 'text/css']];
if ($_SERVER['REQUEST_METHOD'] === 'GET' && isset($files[$path])) {
    header("Content-Type: {$files[$path][1]}; charset=utf-8");
    readfile(dirname(__DIR__) . "/web/{$files[$path][0]}");
    return;
}
try {
    $body = json_decode((string) file_get_contents('php://input', false, null, 0, 1_000_000), true);
    [$status, $data, $headers] = (new App(Database::open()))->handle($_SERVER['REQUEST_METHOD'], $path, $_GET, $body,
        Sessions::tokenFromRequest($_SERVER, $_COOKIE), !empty($_SERVER['HTTPS']));
} catch (\Throwable $e) {
    error_log((string) $e); // the details stay on the server
    [$status, $data, $headers] = [500, ['error' => 'Something went wrong'], []];
}
http_response_code($status);
foreach ($headers as $name => $value) {
    header("$name: $value");
}
if ($data !== null) {
    header('Content-Type: application/json; charset=utf-8');
    echo json_encode($data, JSON_UNESCAPED_UNICODE | JSON_THROW_ON_ERROR);
}
