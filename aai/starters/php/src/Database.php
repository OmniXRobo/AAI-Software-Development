<?php
declare(strict_types=1);

namespace App;

/** The database, with the changes in db/*.sql applied once and in order. */
final class Database
{
    public static function open(?string $folder = null): \PDO
    {
        $folder ??= getenv('APP_DATA') ?: dirname(__DIR__) . '/data';
        if (!is_dir($folder) && !mkdir($folder, 0770, true) && !is_dir($folder)) {
            throw new \RuntimeException("Cannot create the data folder $folder");
        }
        $db = new \PDO("sqlite:$folder/app.db", null, null, [\PDO::ATTR_ERRMODE => \PDO::ERRMODE_EXCEPTION,
            \PDO::ATTR_DEFAULT_FETCH_MODE => \PDO::FETCH_ASSOC, \PDO::ATTR_TIMEOUT => 15]);
        $db->exec('PRAGMA foreign_keys = ON');
        self::migrate($db);
        return $db;
    }

    public static function migrate(\PDO $db): void
    {
        $done = fn (): int => (int) $db->query('PRAGMA user_version')->fetchColumn();
        foreach (glob(dirname(__DIR__) . '/db/*.sql') as $file) {
            $number = (int) basename($file);
            if ($number <= $done()) {
                continue;
            }
            $db->exec('BEGIN IMMEDIATE');
            try {
                if ($number > $done()) { // another request may have been faster
                    $db->exec((string) file_get_contents($file));
                    $db->exec("PRAGMA user_version = $number");
                }
                $db->exec('COMMIT');
            } catch (\Throwable $e) {
                $db->exec('ROLLBACK');
                throw $e;
            }
        }
    }
}
