<?php
declare(strict_types=1);

// Reports free space on the data volume; logs a warning when it is almost full.
$dir = '/var/www/data';
$free = @disk_free_space($dir);
$total = @disk_total_space($dir);

if ($free === false || $total === false || $total <= 0) {
    http_response_code(500);
    error_log('upload: cannot stat data volume ' . $dir);
    echo json_encode(['error' => 'data volume unavailable']);
    exit;
}

$ratio = $free / $total;
// Low space is reported, not failed: a 5xx here would also trip High5xxRate
// and muddy the DiskAlmostFull scenario.
if ($ratio < 0.1) {
    error_log(sprintf('upload: data volume almost full (%.1f%% free)', $ratio * 100));
}

header('Content-Type: application/json');
echo json_encode(['free_bytes' => $free, 'total_bytes' => $total]);
