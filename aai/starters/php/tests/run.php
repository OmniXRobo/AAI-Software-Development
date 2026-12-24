<?php
declare(strict_types=1);

// Runs every tests/*Test.php without PHPUnit, each with its own empty database: php tests/run.php
use App\{App, Database};

require dirname(__DIR__) . '/src/autoload.php';
putenv('APP_ENV=test');
$results = ['PASS' => 0, 'FAIL' => 0];

function check(string $name, bool $ok): void
{
    global $results;
    $word = $ok ? 'PASS' : 'FAIL';
    $results[$word]++;
    echo "$word $name", PHP_EOL;
}

function run(string $file): void
{
    echo basename($file), PHP_EOL;
    $folder = sys_get_temp_dir() . '/app-' . bin2hex(random_bytes(6));
    $db = Database::open($folder);
    $app = new App($db);
    try {
        require $file;
    } catch (\Throwable $e) {
        check(basename($file) . ': ' . $e->getMessage() . " ({$e->getFile()}:{$e->getLine()})", false);
    }
    unset($db, $app);
    gc_collect_cycles();
    array_map('unlink', glob("$folder/*") ?: []);
    @rmdir($folder);
}

array_map('run', glob(__DIR__ . '/*Test.php') ?: []);
echo "{$results['PASS']} passed, {$results['FAIL']} failed", PHP_EOL;
exit($results['FAIL'] > 0 || $results['PASS'] === 0 ? 1 : 0);
