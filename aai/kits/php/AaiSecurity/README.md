# AAI security foundation kit (PHP 8.1+) — V1.0

Classes in namespace `AaiSecurity` (PSR-4 from `lib/AaiSecurity/`): `Passwords` (password_hash, Argon2id/bcrypt),
`Users` and `Sessions` (PDO, prepared statements, random tokens stored hashed, expiry, logout revocation),
`Policy` (role permissions → 401/403, `checkOwner`, `checkGroup`, `checkNotCreator` for separation of duties),
`Audit` (hash-chained, `verify()`), `Csrf` (form tokens). In Laravel, call `Policy::require` from middleware or
a Gate; in plain PHP from the front controller, answering `http_response_code($e->getCode())` on `AccessDenied`.
