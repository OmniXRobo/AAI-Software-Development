<?php

declare(strict_types=1);

namespace App\Core;

/** A request that cannot be done. The code is for the program, the message for the person. */
final class ApiError extends \RuntimeException
{
    /** @param array<string, string> $fields @param list<string> $reasons */
    public function __construct(public readonly int $status, public readonly string $reason, string $message, public readonly array $fields = [],
        public readonly array $reasons = [])
    {
        parent::__construct($message);
    }

    /** @return array<string, mixed> */
    public function body(): array
    {
        return ['error' => ['code' => $this->reason, 'message' => $this->getMessage(), 'fields' => (object) $this->fields, 'reasons' => $this->reasons]];
    }

    public static function notFound(): self
    {
        return new self(404, 'not_found', 'This does not exist, or you may not see it.');
    }

    public static function forbidden(string $message = 'Your role does not permit this.'): self
    {
        return new self(403, 'forbidden', $message);
    }
}
