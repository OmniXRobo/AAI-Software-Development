<?php
namespace AaiSecurity;

/** CSRF tokens for HTML forms when the session is a cookie. */
final class Csrf
{
    public static function token(): string
    {
        if (session_status() !== PHP_SESSION_ACTIVE) {
            session_start(['cookie_httponly' => true, 'cookie_samesite' => 'Strict']);
        }
        return $_SESSION['aai_csrf'] ??= bin2hex(random_bytes(32));
    }

    public static function check(?string $sent): bool
    {
        return is_string($sent) && isset($_SESSION['aai_csrf']) && hash_equals($_SESSION['aai_csrf'], $sent);
    }
}
