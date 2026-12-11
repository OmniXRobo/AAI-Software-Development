<?php
namespace AaiSecurity;

final class User
{
    public function __construct(public readonly string $username, public readonly string $role,
                                public readonly ?string $groupId = null) {}
}
