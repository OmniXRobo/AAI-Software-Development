<?php

declare(strict_types=1);

use App\Http\Api;
use Illuminate\Support\Facades\Route;

Route::pattern('id', '[0-9]{1,18}');
Route::pattern('file', '[0-9]{1,18}');
Route::get('health', [Api::class, 'health']);
Route::post('login', [Api::class, 'signIn']);
Route::post('logout', [Api::class, 'signOut']);
Route::post('password', [Api::class, 'password']);
Route::get('meta', [Api::class, 'meta']);
Route::get('dashboard', [Api::class, 'dashboard']);
Route::get('reports/{key}', [Api::class, 'report']);
Route::get('notes', [Api::class, 'notes']);
Route::post('notes/seen', [Api::class, 'seen']);
Route::match(['GET', 'POST', 'DELETE'], 'views/{entity}', [Api::class, 'views']);
Route::get('options/{entity}/{field}', [Api::class, 'options']);
Route::get('records/{entity}', [Api::class, 'list']);
Route::post('records/{entity}', [Api::class, 'create']);
Route::get('records/{entity}/export', [Api::class, 'export']);
Route::post('records/{entity}/import', [Api::class, 'import']);
Route::get('records/{entity}/{id}', [Api::class, 'get']);
Route::put('records/{entity}/{id}', [Api::class, 'update']);
Route::delete('records/{entity}/{id}', [Api::class, 'delete']);
Route::post('records/{entity}/{id}/actions/{action}', [Api::class, 'act']);
Route::post('records/{entity}/{id}/reverse', [Api::class, 'reverse']);
Route::get('records/{entity}/{id}/audit', [Api::class, 'audit']);
Route::get('records/{entity}/{id}/files', [Api::class, 'files']);
Route::post('records/{entity}/{id}/files', [Api::class, 'attach']);
Route::get('records/{entity}/{id}/files/{file}', [Api::class, 'file']);
Route::get('users', [Api::class, 'users']);
Route::post('users', [Api::class, 'users']);
Route::put('users/{id}', [Api::class, 'users']);
Route::get('units', [Api::class, 'units']);
Route::post('units', [Api::class, 'units']);
Route::put('units/{id}', [Api::class, 'units']);
Route::post('substitute', [Api::class, 'substitute']);
Route::get('audit', [Api::class, 'auditAll']);
