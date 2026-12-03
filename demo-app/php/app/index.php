<?php
declare(strict_types=1);

header('Content-Type: application/json');
echo json_encode([
    'service' => 'demo-app',
    'status' => 'ok',
    'time' => date(DATE_ATOM),
]);
