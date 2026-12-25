<?php

declare(strict_types=1);

namespace App\Http;

use App\Core\ApiError;
use App\Core\Auth;
use App\Core\Definition;
use App\Core\Meta;
use App\Core\People;
use App\Core\Person;
use App\Core\Records;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;
use Illuminate\Http\Response;
use Illuminate\Support\Facades\DB;

/** The addresses of the application (docs/openapi.json). It only reads the request and writes the answer; app/Core does the work. */
final class Api
{
    private const COOKIE = 'app_session';

    private static function token(Request $request): string
    {
        return $request->bearerToken() ?? (string) $request->cookies->get(self::COOKIE, '');
    }

    private static function person(Request $request, bool $any = false): Person
    {
        $person = Auth::person(self::token($request)) ?? throw new ApiError(401, 'session', 'Sign in first.');
        // A form of a foreign page cannot send this header, so it cannot use the cookie to change something.
        if (!$request->isMethodSafe() && $request->bearerToken() === null && $request->header('X-Requested-With') !== 'app') {
            throw new ApiError(403, 'origin', 'The request did not come from this application.');
        }
        if ($person->mustChange && !$any) {
            throw new ApiError(403, 'password_change', 'Change your password first.');
        }
        return $person;
    }

    /** Does the work once, even when the same request arrives again. @param \Closure(): array<mixed> $work */
    private static function once(Request $request, Person $person, int $status, \Closure $work): JsonResponse
    {
        $key = (string) $request->header('Idempotency-Key', '');
        if ($key === '') {
            return new JsonResponse($work(), $status);
        }
        if (strlen($key) > 100) {
            throw new ApiError(400, 'idempotency', 'The key is too long.');
        }
        $digest = hash('sha256', $request->method() . $request->path() . $request->getContent());
        $row = ['member' => $person->id, 'request_key' => $key];
        [$status, $answer] = Definition::transaction(function () use ($row, $digest, $status, $work): array {
            if (DB::table('sys_requests')->insertOrIgnore($row + ['digest' => $digest, 'at' => Definition::now(), 'status' => 0, 'answer' => '']) === 0) {
                $old = DB::table('sys_requests')->where($row)->first();
                if ($old->digest !== $digest) {
                    throw new ApiError(422, 'idempotency', 'This key belongs to another request.');
                }
                return [(int) $old->status, $old->answer];
            }
            $answer = json_encode($work(), JSON_THROW_ON_ERROR | JSON_UNESCAPED_UNICODE);
            DB::table('sys_requests')->where($row)->update(['status' => $status, 'answer' => $answer]);
            return [$status, $answer];
        });
        return JsonResponse::fromJsonString($answer, $status);
    }

    /** @return array<string, mixed> */
    private static function values(Request $request): array
    {
        $values = $request->json('values');
        return is_array($values) ? $values : throw new ApiError(400, 'request', 'The request needs values.');
    }

    /** @return array<string, mixed> */
    private static function ask(Request $request): array
    {
        $ask = array_map(fn ($v) => is_array($v) ? '' : (string) $v, $request->query());
        $filter = json_decode($ask['filter'] ?? '[]', true);
        if (!is_array($filter) || count($filter) > 30) {
            throw new ApiError(400, 'filter', 'This filter is not known.');
        }
        return ['filter' => array_values($filter)] + $ask;
    }

    public function signIn(Request $request): JsonResponse
    {
        [$token, $person] = Auth::signIn((string) $request->json('username', ''), (string) $request->json('password', ''));
        return (new JsonResponse(['token' => $token, 'must_change' => $person->mustChange]))
            ->withCookie(cookie(self::COOKIE, $token, 600, '/', null, $request->isSecure(), true, false, 'strict'));
    }

    public function signOut(Request $request): JsonResponse
    {
        self::person($request, true);
        Auth::signOut(self::token($request));
        return (new JsonResponse(['done' => true]))->withoutCookie(self::COOKIE);
    }

    public function password(Request $request): JsonResponse
    {
        Auth::change(self::person($request, true), (string) $request->json('old', ''), (string) $request->json('new', ''), self::token($request));
        return new JsonResponse(['done' => true]);
    }

    public function meta(Request $request): JsonResponse
    {
        return new JsonResponse(Meta::for(self::person($request, true)));
    }

    public function list(Request $request, string $entity): JsonResponse
    {
        return new JsonResponse((new Records(self::person($request)))->list($entity, self::ask($request)));
    }

    public function get(Request $request, string $entity, int $id): JsonResponse
    {
        return new JsonResponse((new Records(self::person($request)))->get($entity, $id));
    }

    public function create(Request $request, string $entity): JsonResponse
    {
        $person = self::person($request);
        return self::once($request, $person, 201, fn () => (new Records($person))->create($entity, self::values($request)));
    }

    public function update(Request $request, string $entity, int $id): JsonResponse
    {
        return new JsonResponse((new Records(self::person($request)))->update($entity, $id, (int) $request->json('version'), self::values($request)));
    }

    public function delete(Request $request, string $entity, int $id): JsonResponse
    {
        (new Records(self::person($request)))->delete($entity, $id, (int) $request->query('version'));
        return new JsonResponse(['done' => true]);
    }

    public function act(Request $request, string $entity, int $id, string $action): JsonResponse
    {
        $person = self::person($request);
        return self::once($request, $person, 200, fn () => (new Records($person))->act($entity, $id, $action, (int) $request->json('version'),
            mb_substr((string) $request->json('comment', ''), 0, 2000), (string) $request->json('to', '')));
    }

    public function reverse(Request $request, string $entity, int $id): JsonResponse
    {
        $person = self::person($request);
        return self::once($request, $person, 201, fn () => (new Records($person))->reverse($entity, $id, mb_substr((string) $request->json('comment', ''), 0, 2000)));
    }

    public function audit(Request $request, string $entity, int $id): JsonResponse
    {
        return new JsonResponse((new Records(self::person($request)))->audit($entity, $id));
    }

    public function options(Request $request, string $entity, string $field): JsonResponse
    {
        $parents = json_decode((string) $request->query('parents', '{}'), true);
        return new JsonResponse((new Records(self::person($request)))->options($entity, $field, is_array($parents) ? $parents : [], (string) $request->query('q', '')));
    }

    public function export(Request $request, string $entity): Response
    {
        return new Response("\u{FEFF}" . (new Records(self::person($request)))->export($entity, self::ask($request)), 200,
            ['Content-Type' => 'text/csv; charset=UTF-8', 'Content-Disposition' => "attachment; filename=\"$entity.csv\""]);
    }

    public function import(Request $request, string $entity): JsonResponse
    {
        return new JsonResponse((new Records(self::person($request)))->import($entity, (string) $request->json('csv', ''), (bool) $request->json('try', false)));
    }

    public function files(Request $request, string $entity, int $id): JsonResponse
    {
        return new JsonResponse((new Records(self::person($request)))->files($entity, $id));
    }

    public function attach(Request $request, string $entity, int $id): JsonResponse
    {
        $content = base64_decode((string) $request->json('content', ''), true);
        return new JsonResponse((new Records(self::person($request)))->attach($entity, $id, (string) $request->json('name', ''), $content === false ? '' : $content), 201);
    }

    public function file(Request $request, string $entity, int $id, int $file): Response
    {
        [$name, $content] = (new Records(self::person($request)))->file($entity, $id, $file);
        return new Response($content, 200, ['Content-Type' => 'application/octet-stream', 'Content-Disposition' => "attachment; filename*=UTF-8''" . rawurlencode($name)]);
    }

    public function report(Request $request, string $key): JsonResponse
    {
        return new JsonResponse((new Records(self::person($request)))->report($key));
    }

    public function dashboard(Request $request): JsonResponse
    {
        $person = self::person($request);
        $records = new Records($person);
        $reports = [];
        foreach (Definition::all()['reports'] as $key => $r) {
            if ($r['dashboard']) {
                try {
                    $reports[] = $records->report($key);
                } catch (ApiError) {
                    continue;  // not for this person
                }
            }
        }
        return new JsonResponse(['tasks' => $records->tasks(), 'reports' => $reports,
            'notes' => DB::table('sys_notes')->where('member', $person->id)->where('seen', false)->count()]);
    }

    public function notes(Request $request): JsonResponse
    {
        return new JsonResponse(DB::table('sys_notes')->where('member', self::person($request)->id)->orderByDesc('id')->limit(100)->get()->map(fn ($n) => [
            'id' => (int) $n->id, 'at' => str_replace(' ', 'T', $n->at), 'entity' => $n->entity, 'record_id' => (int) $n->record_id, 'message' => $n->message,
            'message_ar' => $n->message_ar, 'seen' => (bool) $n->seen])->all());
    }

    public function seen(Request $request): JsonResponse
    {
        DB::table('sys_notes')->where('member', self::person($request)->id)->update(['seen' => true]);
        return new JsonResponse(['done' => true]);
    }

    public function views(Request $request, string $entity): JsonResponse
    {
        $q = DB::table('sys_views')->where('member', self::person($request)->id)->where('entity', $entity);
        if ($request->isMethod('POST')) {
            $name = trim((string) $request->json('name', ''));
            $settings = json_encode($request->json('settings', []), JSON_THROW_ON_ERROR);
            if ($name === '' || mb_strlen($name) > 80 || strlen($settings) > 20000) {
                throw new ApiError(422, 'validation', 'A view needs a name of at most 80 characters.', ['name' => 'invalid']);
            }
            Definition::entity($entity);
            DB::table('sys_views')->updateOrInsert(['member' => self::person($request)->id, 'entity' => $entity, 'name' => $name], ['settings' => $settings]);
        }
        if ($request->isMethod('DELETE')) {
            (clone $q)->where('id', (int) $request->query('id'))->delete();
        }
        return new JsonResponse($q->orderBy('name')->get()->map(fn ($v) => ['id' => (int) $v->id, 'name' => $v->name, 'settings' => json_decode($v->settings)])->all());
    }

    public function users(Request $request, ?int $id = null): JsonResponse
    {
        $people = new People(self::person($request));
        return new JsonResponse($request->isMethod('GET') ? $people->users() : $people->save($id, $request->json()->all()));
    }

    public function units(Request $request, ?int $id = null): JsonResponse
    {
        $people = new People(self::person($request));
        return new JsonResponse($request->isMethod('GET') ? $people->units() : $people->saveUnit($id, $request->json()->all()));
    }

    public function substitute(Request $request): JsonResponse
    {
        return new JsonResponse((new People(self::person($request)))->substitute((string) $request->json('username', ''), (string) $request->json('until', '')));
    }

    public function auditAll(Request $request): JsonResponse
    {
        return new JsonResponse((new People(self::person($request)))->audit((int) $request->query('page', '1')));
    }

    public function health(): JsonResponse
    {
        DB::table('sys_users')->limit(1)->value('id');
        return new JsonResponse(['status' => 'ok', 'blueprint' => substr(Definition::all()['blueprint'], 0, 12)]);
    }
}
