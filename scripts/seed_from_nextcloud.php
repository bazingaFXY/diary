<?php
/**
 * Optional migration helper: export Nextcloud `oc_diary` rows to YYYY-MM-DD.md.
 * Intended to run inside a Nextcloud container; not required for normal Diary use.
 *
 *   docker exec -i nextcloud php - <<'PHP'
 *   ... paste this file ...
 *   PHP
 */


include '/var/www/html/config/config.php';
if (!isset($CONFIG) || !is_array($CONFIG)) {
    fwrite(STDERR, "failed to load Nextcloud \$CONFIG\n");
    exit(1);
}

$outDir = getenv('DIARY_OUT') ?: '/tmp/nc-diary-export';
$prefix = $CONFIG['dbtableprefix'] ?? 'oc_';
$table = $prefix . 'diary';

$host = $CONFIG['dbhost'];
$port = null;
if (strpos($host, ':') !== false) {
    [$host, $port] = explode(':', $host, 2);
}
$dsn = 'mysql:host=' . $host . ';dbname=' . $CONFIG['dbname'] . ';charset=utf8mb4';
if ($port) {
    $dsn .= ';port=' . $port;
}

$pdo = new PDO($dsn, $CONFIG['dbuser'], $CONFIG['dbpassword'], [
    PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION,
]);

$rows = $pdo->query(
    "SELECT uid, entry_date, entry_content FROM `{$table}` ORDER BY uid, entry_date"
)->fetchAll(PDO::FETCH_ASSOC);

$n = 0;
foreach ($rows as $row) {
    $dir = $outDir . '/' . $row['uid'];
    if (!is_dir($dir)) {
        mkdir($dir, 0755, true);
    }
    $body = (string)($row['entry_content'] ?? '');
    if ($body !== '' && substr($body, -1) !== "\n") {
        $body .= "\n";
    }
    file_put_contents($dir . '/' . $row['entry_date'] . '.md', $body);
    $n++;
}
echo "exported={$n} out={$outDir}\n";
