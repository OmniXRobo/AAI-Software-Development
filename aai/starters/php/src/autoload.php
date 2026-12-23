<?php
declare(strict_types=1);

// Loads classes without Composer: App\X from src/X.php, and the security kit.
require_once dirname(__DIR__) . '/lib/AaiSecurity/autoload.php';
spl_autoload_register(static function (string $class): void {
    if (str_starts_with($class, 'App\\') && is_file($file = __DIR__ . '/' . str_replace('\\', '/', substr($class, 4)) . '.php')) {
        require $file;
    }
});
