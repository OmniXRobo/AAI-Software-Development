<?php

declare(strict_types=1);

namespace App\Core;

/** Tables as CSV files (RFC 4180, UTF-8). */
final class Csv
{
    /** A text that a spreadsheet would read as a formula gets a sign in front. @param list<mixed> $cells */
    public static function line(array $cells): string
    {
        return implode(',', array_map(function (mixed $v): string {
            $text = (string) $v;
            if (preg_match('/^[=+\-@\t\r]/', $text) && !preg_match('/^-?[0-9]+(\.[0-9]+)?$/D', $text)) {
                $text = "'$text";
            }
            return preg_match('/[",\r\n]/', $text) ? '"' . str_replace('"', '""', $text) . '"' : $text;
        }, $cells)) . "\r\n";
    }

    /** @return list<list<string>> */
    public static function read(string $text): array
    {
        $rows = [];
        $row = [];
        $cell = '';
        $quoted = false;
        $text = preg_replace('/^\xEF\xBB\xBF/', '', str_replace("\r\n", "\n", $text)) . "\n";
        for ($i = 0, $n = strlen($text); $i < $n; $i++) {
            $c = $text[$i];
            if ($quoted) {
                if ($c !== '"') {
                    $cell .= $c;
                } elseif (($text[$i + 1] ?? '') === '"') {
                    $cell .= '"';
                    $i++;
                } else {
                    $quoted = false;
                }
            } elseif ($c === '"' && $cell === '') {
                $quoted = true;
            } elseif ($c === ',' || $c === "\n") {
                $row[] = $cell;
                $cell = '';
                if ($c === "\n") {
                    if ($row !== ['']) {
                        $rows[] = $row;
                    }
                    $row = [];
                }
            } else {
                $cell .= $c;
            }
        }
        return $rows;
    }
}
