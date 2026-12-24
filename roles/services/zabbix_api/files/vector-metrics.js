// Reduce the local exporter response before storing the active check.
var result = {errors: 0, discarded: 0, received: 0, seen: {}};
var used = 0, capacity = 0;
var lines = value.split(/\r?\n/);
for (var i = 0; i < lines.length; ++i) {
    var sample = /^(\w+)\{(.*)\}\s+(\S+)/.exec(lines[i]);
    if (!sample) continue;
    var labels = sample[2], n = Number(sample[3]);
    if (!isFinite(n)) throw 'invalid Vector counter';
    switch (sample[1]) {
        case 'vector_buffer_size_bytes':
            if (/buffer_type="disk"/.test(labels)) used += n;
            break;
        case 'vector_buffer_max_size_bytes':
            if (/buffer_type="disk"/.test(labels)) capacity += n;
            break;
        case 'vector_component_errors_total': result.errors += n; break;
        case 'vector_component_discarded_events_total':
            if (!/component_id="counters"/.test(labels)) result.discarded += n;
            break;
        case 'vector_component_received_events_total':
            if (/component_id="(forward|central)"/.test(labels)) result.received += n;
            break;
        case 'central_last_received_seconds':
            var sender = /sender="([a-z][a-z0-9-]*)"/.exec(labels);
            if (sender) result.seen[sender[1]] = n;
            break;
    }
}
if (capacity <= 0) throw 'missing Vector disk buffer';
result.buffer = 100 * used / capacity;
return JSON.stringify(result);
