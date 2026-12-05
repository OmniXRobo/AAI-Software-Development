<?php
namespace AaiSecurity;

/** Password storage with PHP's password_hash (Argon2id when available, otherwise bcrypt). */
final class Passwords
{
    public const MIN_LENGTH = 8;

    public static function hash(string $password): string
    {
        if (strlen($password) < self::MIN_LENGTH) {
            throw new \InvalidArgumentException('A password needs at least ' . self::MIN_LENGTH . ' characters');
        }
        $algo = defined('PASSWORD_ARGON2ID') ? PASSWORD_ARGON2ID : PASSWORD_BCRYPT;
        return password_hash($password, $algo);
    }

    public static function verify(string $password, string $hash): bool
    {
        return password_verify($password, $hash);
    }
}
