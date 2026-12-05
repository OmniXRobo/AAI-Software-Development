<?php
namespace AaiSecurity;

/** Append-only audit log with a SHA-256 hash chain. */
final class Audit
{
    private const GENESIS = '0000000000000000000000000000000000000000000000000000000000000000';

    public function __construct(private \PDO $db)
    {
        $db->exec('CREATE TABLE IF NOT EXISTS aai_audit (id INTEGER PRIMARY KEY AUTOINCREMENT, ts VARCHAR(40) NOT NULL,'
            . ' actor VARCHAR(100) NOT NULL, action VARCHAR(100) NOT NULL, target VARCHAR(200), details TEXT,'
            . ' prev CHAR(64) NOT NULL, hash CHAR(64) NOT NULL)');
    }

    private static function h(string ...$parts): string
    {
        return hash('sha256', implode('|', $parts));
    }

    public function log(string $actor, string $action, string $target = '', array $details = []): void
    {
        $ts = gmdate('c');
        $det = json_encode($details, JSON_UNESCAPED_UNICODE);
        $prev = $this->db->query('SELECT hash FROM aai_audit ORDER BY id DESC LIMIT 1')->fetchColumn() ?: self::GENESIS;
        $this->db->prepare('INSERT INTO aai_audit (ts, actor, action, target, details, prev, hash) VALUES (?,?,?,?,?,?,?)')
            ->execute([$ts, $actor, $action, $target, $det, $prev, self::h($prev, $ts, $actor, $action, $target, $det)]);
    }

    public function verify(): bool
    {
        $prev = self::GENESIS;
        foreach ($this->db->query('SELECT * FROM aai_audit ORDER BY id', \PDO::FETCH_ASSOC) as $r) {
            if ($r['prev'] !== $prev || $r['hash'] !== self::h($prev, $r['ts'], $r['actor'], $r['action'],
                    (string)$r['target'], (string)$r['details'])) {
                return false;
            }
            $prev = $r['hash'];
        }
        return true;
    }
}
