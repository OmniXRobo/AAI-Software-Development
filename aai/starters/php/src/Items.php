<?php
declare(strict_types=1);

namespace App;

/** Items: the example to copy for each kind of record. Rules live here, away from HTTP, so tests can call them. */
final class Items
{
    public function __construct(private \PDO $db)
    {
    }

    public function search(string $text = ''): array
    {
        $like = '%' . addcslashes($text, '\\%_') . '%';
        $q = $this->db->prepare("SELECT * FROM items WHERE code LIKE ? ESCAPE '\\' OR name LIKE ? ESCAPE '\\' ORDER BY code LIMIT 200");
        $q->execute([$like, $like]);
        return $q->fetchAll();
    }

    public function save(mixed $data, ?int $id = null): array
    {
        $values = [...$this->clean($data), gmdate('c')];
        try {
            if ($id === null) {
                $this->db->prepare('INSERT INTO items (code, name, status, updated_at) VALUES (?, ?, ?, ?)')->execute($values);
                $id = (int) $this->db->lastInsertId();
            } else {
                $q = $this->db->prepare('UPDATE items SET code=?, name=?, status=?, updated_at=? WHERE id=?');
                $q->execute([...$values, $id]);
                if ($q->rowCount() === 0) {
                    throw new Refused('There is no such item', 404);
                }
            }
        } catch (\PDOException $e) {
            throw $e->getCode() === '23000' ? new Refused('This code is already used', 409) : $e;
        }
        $q = $this->db->prepare('SELECT * FROM items WHERE id=?');
        $q->execute([$id]);
        return $q->fetch();
    }

    public function delete(int $id): void
    {
        $q = $this->db->prepare('DELETE FROM items WHERE id=?');
        $q->execute([$id]);
        if ($q->rowCount() === 0) {
            throw new Refused('There is no such item', 404);
        }
    }

    /** @return array{string, string, string} */
    private function clean(mixed $data): array
    {
        $read = fn (string $key): string => is_array($data) && is_scalar($data[$key] ?? null) ? trim((string) $data[$key]) : '';
        [$code, $name, $status] = [$read('code'), $read('name'), $read('status') ?: 'active'];
        $length = fn (string $x): int => (int) preg_match_all('/./su', $x);
        if ($length($code) < 1 || $length($code) > 20) {
            throw new Refused('The code must have 1 to 20 characters');
        }
        if ($length($name) < 1 || $length($name) > 100) {
            throw new Refused('The name must have 1 to 100 characters');
        }
        if (!in_array($status, ['active', 'inactive'], true)) {
            throw new Refused('The status must be active or inactive');
        }
        return [$code, $name, $status];
    }
}
