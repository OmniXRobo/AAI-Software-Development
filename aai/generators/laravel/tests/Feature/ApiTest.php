<?php

declare(strict_types=1);

namespace Tests\Feature;

use App\Core\Auth;
use App\Core\Definition;
use App\Core\Records;
use Illuminate\Foundation\Testing\RefreshDatabase;
use Illuminate\Foundation\Testing\TestCase;
use Illuminate\Support\Facades\DB;

/** What must hold for every entity, whatever the blueprint says. */
final class ApiTest extends TestCase
{
    use RefreshDatabase;

    private function account(string $name, bool $admin = false): string
    {
        DB::table('sys_users')->insert(['username' => $name, 'name' => $name, 'password' => Auth::hash('Only-for-tests-42'), 'active' => true, 'admin' => $admin]);
        return $this->postJson('/api/login', ['username' => $name, 'password' => 'Only-for-tests-42'])->assertOk()->json('token');
    }

    public function test_nothing_without_sign_in(): void
    {
        foreach (array_keys(Definition::all()['entities']) as $name) {
            $this->getJson("/api/records/$name")->assertStatus(401);
            $this->postJson("/api/records/$name", ['values' => []])->assertStatus(401);
        }
        $this->getJson('/api/meta')->assertStatus(401);
        $this->getJson('/api/users')->assertStatus(401);
    }

    public function test_an_account_without_a_role_changes_nothing(): void
    {
        $token = $this->account('nobody');
        foreach (Definition::all()['entities'] as $name => $e) {
            $this->withToken($token)->postJson("/api/records/$name", ['values' => []])->assertStatus(403);
            $this->withToken($token)->getJson("/api/records/$name")->assertStatus(in_array('*', $e['access']['read'], true) ? 200 : 403);
        }
        $this->withToken($token)->getJson('/api/users')->assertStatus(403);
        $this->withToken($token)->getJson('/api/audit')->assertStatus(403);
    }

    public function test_the_account_is_locked_after_five_wrong_passwords(): void
    {
        $this->account('locked');
        for ($i = 0; $i < 5; $i++) {
            $this->postJson('/api/login', ['username' => 'locked', 'password' => 'wrong'])->assertStatus(401);
        }
        $this->postJson('/api/login', ['username' => 'locked', 'password' => 'Only-for-tests-42'])->assertStatus(401);
    }

    public function test_a_cookie_alone_changes_nothing(): void
    {
        $token = $this->account('cookie', true);
        $this->withUnencryptedCookie('app_session', $token)->withCredentials()
            ->postJson('/api/units', ['kind' => 'company', 'code' => 'A', 'name' => 'A'])->assertStatus(403);
    }

    public function test_the_first_account_is_made_once(): void
    {
        $this->assertNotNull(Auth::first());
        $this->assertNull(Auth::first());
        $this->assertSame(0, Records::tick());
    }
}
