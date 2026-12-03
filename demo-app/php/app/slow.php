<?php
declare(strict_types=1);

// Simulates a slow downstream dependency (database, third-party API...).
// The delay is capped so nobody can tie a worker up forever.
const MAX_DELAY_MS = 10000;

$delayMs = max(0, min((int)($_GET['ms'] ?? 200), MAX_DELAY_MS));
usleep($delayMs * 1000);

if ($delayMs >= 2000) {
    error_log(sprintf('slow request: downstream call took %d ms (uri=%s)', $delayMs, $_SERVER['REQUEST_URI'] ?? '?'));
}

header('Content-Type: application/json');
echo json_encode(['service' => 'demo-app', 'delay_ms' => $delayMs]);
