<?php
declare(strict_types=1);

namespace App;

/** The request breaks a rule. The code is the HTTP answer. */
final class Refused extends \RuntimeException
{
    public function __construct(string $message, int $status = 400)
    {
        parent::__construct($message, $status);
    }
}
