<?php

declare(strict_types=1);

namespace App\Core;

/** Content of attached files, outside the public folder and named by its checksum. */
final class Files
{
    private const TYPES = ['pdf', 'png', 'jpg', 'jpeg', 'docx', 'xlsx', 'csv', 'txt'];
    private const LARGEST = 10 * 1024 * 1024;

    public static function check(string $name, string $content): void
    {
        if (!preg_match('/^[^\x00-\x1f\/\\\\:*?"<>|]{1,190}$/uD', $name) || str_starts_with($name, '.')
            || !in_array(strtolower(pathinfo($name, PATHINFO_EXTENSION)), self::TYPES, true)) {
            throw new ApiError(422, 'file', 'Permitted are files of the types ' . implode(', ', self::TYPES) . '.');
        }
        if ($content === '' || strlen($content) > self::LARGEST) {
            throw new ApiError(422, 'file', 'A file has at most 10 MB and is not empty.');
        }
    }

    private static function folder(): string
    {
        $folder = (env('APP_STORAGE') ?: storage_path('app')) . '/files';
        if (!is_dir($folder)) {
            mkdir($folder, 0700, true);
        }
        return $folder;
    }

    public static function keep(string $content): string
    {
        $hash = hash('sha256', $content);
        $path = self::folder() . "/$hash";
        if (!is_file($path)) {
            file_put_contents("$path.new", $content, LOCK_EX);
            rename("$path.new", $path);
        }
        return $hash;
    }

    public static function read(string $hash): string
    {
        $content = @file_get_contents(self::folder() . "/$hash");
        if ($content === false || hash('sha256', $content) !== $hash) {
            throw new ApiError(500, 'file', 'The stored file is missing or damaged.');
        }
        return $content;
    }
}
