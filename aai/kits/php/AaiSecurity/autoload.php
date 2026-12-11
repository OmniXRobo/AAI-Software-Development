<?php
// Without Composer: require 'lib/AaiSecurity/autoload.php'. With Composer: "psr-4": {"AaiSecurity\\": "lib/AaiSecurity/"}.
spl_autoload_register(function (string $class): void {
    if (str_starts_with($class, 'AaiSecurity\\')) {
        $f = __DIR__ . '/' . substr($class, 12) . '.php';
        if (is_file($f)) {
            require $f;
        }
    }
});
