extends SceneTree
## G7: read a MYCS4 world ledger over HTTP Range from Godot 4.7.2.
##
## The pack is never downloaded. The demo reads the fixed header, the section
## directory, the manifest, the record index and the key blob (a directory, not
## the data), then fetches ONE tick record per read, recomputes each tick's
## chain hash in GDScript, and saves/restores a branch per playtest.
##
##   godot --headless --path examples/godot --script res://demo.gd -- \
##     --pack=http://127.0.0.1:8768/snapshot.mycs --world=synmergia \
##     --playtests=3 --out=/tmp/receipt.json

const MAGIC := "MYCS4\n"
const HEADER_SIZE := 64
const ENTRY_SIZE := 32
const SECTION_MANIFEST := 1
const SECTION_RECORD_INDEX := 2
const SECTION_KEY_BLOB := 3
const SECTION_PAYLOAD_BLOB := 4
const TIMEOUT_MS := 20000


class RangePack:
	var host := ""
	var port := 0
	var path := "/"
	var size := 0
	var ranges := 0
	var bytes_read := 0

	func _init(url: String) -> void:
		var rest := url
		if rest.begins_with("http://"):
			rest = rest.substr(7)
		var slash := rest.find("/")
		var authority := rest.substr(0, slash)
		path = rest.substr(slash)
		var colon := authority.find(":")
		if colon < 0:
			host = authority
			port = 80
		else:
			host = authority.substr(0, colon)
			port = int(authority.substr(colon + 1))

	func read(offset: int, length: int) -> PackedByteArray:
		if length <= 0:
			return PackedByteArray()
		ranges += 1
		var client := HTTPClient.new()
		if client.connect_to_host(host, port) != OK:
			return _fail("cannot connect to %s:%d" % [host, port])
		var deadline := Time.get_ticks_msec() + TIMEOUT_MS
		while client.get_status() in [HTTPClient.STATUS_RESOLVING, HTTPClient.STATUS_CONNECTING]:
			client.poll()
			OS.delay_msec(1)
			if Time.get_ticks_msec() > deadline:
				return _fail("connect timeout")
		if client.get_status() != HTTPClient.STATUS_CONNECTED:
			return _fail("not connected (%d)" % client.get_status())
		var header := "Range: bytes=%d-%d" % [offset, offset + length - 1]
		if client.request(HTTPClient.METHOD_GET, path, PackedStringArray([header])) != OK:
			return _fail("request refused")
		while client.get_status() == HTTPClient.STATUS_REQUESTING:
			client.poll()
			OS.delay_msec(1)
			if Time.get_ticks_msec() > deadline:
				return _fail("request timeout")
		if not client.has_response():
			return _fail("no response")
		var code := client.get_response_code()
		if code != 206:
			return _fail("range refused: HTTP %d" % code)
		var body := PackedByteArray()
		var idle := 0
		while body.size() < length and Time.get_ticks_msec() < deadline:
			client.poll()
			var status := client.get_status()
			if status in [
				HTTPClient.STATUS_BODY,
				HTTPClient.STATUS_CONNECTED,
				HTTPClient.STATUS_DISCONNECTED,
				HTTPClient.STATUS_CONNECTION_ERROR,
			]:
				var chunk := client.read_response_body_chunk()
				if chunk.size() > 0:
					body.append_array(chunk)
					idle = 0
					continue
			if status in [
				HTTPClient.STATUS_CONNECTED,
				HTTPClient.STATUS_DISCONNECTED,
				HTTPClient.STATUS_CONNECTION_ERROR,
			]:
				break
			idle += 1
			if idle > 500:
				break
			OS.delay_msec(1)
		client.close()
		if body.size() != length:
			return _fail("short read: %d of %d bytes" % [body.size(), length])
		bytes_read += body.size()
		return body

	func _fail(message: String) -> PackedByteArray:
		push_error(message)
		return PackedByteArray()


func _init() -> void:
	var options := _options()
	var url: String = options.get("pack", "http://127.0.0.1:8768/snapshot.mycs")
	var world: String = options.get("world", "synmergia")
	var playtests := int(options.get("playtests", "3"))
	var chain_depth := int(options.get("chain", "64"))
	var out_path: String = options.get("out", "")
	var pack := RangePack.new(url)
	var receipt := {"ok": false, "pack": url, "world": world}

	var header := _read_header(pack)
	if header.is_empty():
		_receipt(receipt, out_path)
		quit(1)
		return
	receipt["file_size"] = header["file_length"]
	receipt["sections"] = header["sections"].keys()

	var manifest: Variant = JSON.parse_string(
		pack.read(
			header["sections"][SECTION_MANIFEST]["offset"],
			header["sections"][SECTION_MANIFEST]["length"]
		).get_string_from_utf8()
	)
	if typeof(manifest) != TYPE_DICTIONARY:
		receipt["error"] = "manifest is not JSON"
		_receipt(receipt, out_path)
		quit(1)
		return
	var count := int(manifest.get("count", 0))
	receipt["keys"] = count
	receipt["dim"] = manifest.get("dim")

	var keys := _read_keys(pack, header, count)
	if keys.is_empty():
		receipt["error"] = "no keys"
		_receipt(receipt, out_path)
		quit(1)
		return
	var head_tick := _head_tick(keys, world)
	if head_tick < 0:
		receipt["error"] = "no ticks for world %s" % world
		_receipt(receipt, out_path)
		quit(1)
		return
	receipt["head_tick"] = head_tick
	receipt["head_record_bytes"] = _record_bytes(pack, header, keys[_tick_key(world, head_tick)])

	var chain := _verify_chain(pack, header, keys, world, head_tick, chain_depth)
	receipt["chain"] = chain
	var branches := _playtests(pack, header, keys, world, head_tick, playtests, out_path)
	receipt["branches"] = branches
	receipt["ranges"] = pack.ranges
	receipt["bytes_read"] = pack.bytes_read
	receipt["file_size"] = pack.size
	receipt["fraction_read"] = (
		float(pack.bytes_read) / float(pack.size) if pack.size else 0.0
	)
	receipt["ok"] = (
		chain["ok"] and branches.all(func(branch): return branch["restored"])
	)
	_receipt(receipt, out_path)
	quit(0 if receipt["ok"] else 1)


func _options() -> Dictionary:
	var options := {}
	for arg in OS.get_cmdline_user_args():
		if not arg.begins_with("--"):
			continue
		var body := arg.substr(2)
		var eq := body.find("=")
		if eq < 0:
			options[body] = "true"
		else:
			options[body.substr(0, eq)] = body.substr(eq + 1)
	return options


func _read_header(pack) -> Dictionary:
	var raw: PackedByteArray = pack.read(0, HEADER_SIZE)
	if raw.size() != HEADER_SIZE:
		return {}
	if raw.slice(0, 6).get_string_from_ascii() != MAGIC:
		push_error("not a MYCS4 snapshot")
		return {}
	var version := raw.decode_u16(6)
	var section_count := raw.decode_u32(12)
	var file_length := raw.decode_u64(16)
	var directory_offset := raw.decode_u64(24)
	var directory_length := raw.decode_u32(32)
	var crc := raw.decode_u32(36)
	if version != 1:
		push_error("unsupported header version %d" % version)
		return {}
	if _crc32(raw.slice(0, 36)) != crc:
		push_error("header checksum mismatch")
		return {}
	var directory: PackedByteArray = pack.read(directory_offset, directory_length)
	if directory.size() != section_count * ENTRY_SIZE:
		push_error("truncated directory")
		return {}
	var sections := {}
	for index in section_count:
		var chunk := directory.slice(index * ENTRY_SIZE, (index + 1) * ENTRY_SIZE)
		sections[chunk.decode_u32(0)] = {
			"offset": chunk.decode_u64(8),
			"length": chunk.decode_u64(16),
		}
	pack.size = file_length
	return {"file_length": file_length, "sections": sections}


func _read_keys(pack, header: Dictionary, count: int) -> Dictionary:
	var sections: Dictionary = header["sections"]
	var index_section: Dictionary = sections[SECTION_RECORD_INDEX]
	var key_section: Dictionary = sections[SECTION_KEY_BLOB]
	var index_bytes: PackedByteArray = pack.read(
		index_section["offset"], (count + 1) * 16
	)
	if index_bytes.size() != (count + 1) * 16:
		return {}
	var key_blob: PackedByteArray = pack.read(key_section["offset"], key_section["length"])
	if key_blob.size() != key_section["length"]:
		return {}
	var keys := {}
	for item in count:
		var key_start := index_bytes.decode_u64(item * 16)
		var key_end := index_bytes.decode_u64((item + 1) * 16)
		keys[key_blob.slice(key_start, key_end).get_string_from_utf8()] = item
	return keys


func _record(pack, header: Dictionary, index: int) -> Variant:
	var sections: Dictionary = header["sections"]
	var index_section: Dictionary = sections[SECTION_RECORD_INDEX]
	var payload_section: Dictionary = sections[SECTION_PAYLOAD_BLOB]
	var pair: PackedByteArray = pack.read(index_section["offset"] + index * 16, 32)
	if pair.size() != 32:
		return null
	var payload_start := pair.decode_u64(8)
	var payload_end := pair.decode_u64(24)
	if payload_end <= payload_start:
		return null
	var raw: PackedByteArray = pack.read(
		payload_section["offset"] + payload_start, payload_end - payload_start
	)
	return JSON.parse_string(raw.get_string_from_utf8())


func _record_bytes(pack, header: Dictionary, index: int) -> int:
	var sections: Dictionary = header["sections"]
	var pair: PackedByteArray = pack.read(
		sections[SECTION_RECORD_INDEX]["offset"] + index * 16, 32
	)
	if pair.size() != 32:
		return 0
	return int(pair.decode_u64(24) - pair.decode_u64(8))


func _tick_key(world: String, tick: int) -> String:
	return "world:%s:tick:%016d" % [world, tick]


func _head_tick(keys: Dictionary, world: String) -> int:
	var prefix := "world:%s:tick:" % world
	var head := -1
	for key in keys:
		if String(key).begins_with(prefix):
			head = maxi(head, int(String(key).substr(prefix.length())))
	return head


func _verify_chain(pack, header: Dictionary, keys: Dictionary, world: String, head_tick: int, depth: int) -> Dictionary:
	var checked := 0
	var failures: Array = []
	var expected := ""
	for tick in range(head_tick, maxi(head_tick - depth, -1), -1):
		var key := _tick_key(world, tick)
		if not keys.has(key):
			failures.append({"tick": tick, "reason": "missing"})
			break
		var record: Variant = _record(pack, header, keys[key])
		if typeof(record) != TYPE_DICTIONARY:
			failures.append({"tick": tick, "reason": "unreadable"})
			break
		var recomputed := _chain_hash(record)
		if String(record.get("hash", "")) != recomputed:
			failures.append({
				"tick": tick,
				"reason": "hash",
				"expected": recomputed,
				"found": record.get("hash"),
			})
			break
		if expected != "" and String(record.get("hash", "")) != expected:
			failures.append({
				"tick": tick,
				"reason": "link",
				"expected": expected,
				"found": record.get("hash"),
			})
			break
		expected = String(record.get("prev_hash", ""))
		checked += 1
	return {"checked": checked, "ok": failures.is_empty(), "failures": failures}


func _chain_hash(record: Dictionary) -> String:
	var body := JSON.stringify(
		{
			"actions_digest": record.get("actions_digest", ""),
			"prev_hash": record.get("prev_hash", ""),
			"state_hash": record.get("state_hash", ""),
			"tick": int(record.get("tick", 0)),
		},
		"",
		true
	)
	var context := HashingContext.new()
	context.start(HashingContext.HASH_SHA256)
	context.update(body.to_utf8_buffer())
	return context.finish().hex_encode()


func _playtests(pack, header: Dictionary, keys: Dictionary, world: String, head_tick: int, count: int, out_path: String) -> Array:
	var branches: Array = []
	var directory := out_path.get_base_dir() if out_path != "" else "."
	DirAccess.make_dir_recursive_absolute(directory)
	for playtest in count:
		var tick := maxi(head_tick - playtest, 0)
		var key := _tick_key(world, tick)
		if not keys.has(key):
			branches.append({"playtest": playtest, "tick": tick, "restored": false})
			continue
		var record: Variant = _record(pack, header, keys[key])
		if typeof(record) != TYPE_DICTIONARY:
			branches.append({"playtest": playtest, "tick": tick, "restored": false})
			continue
		var branch := {
			"playtest": playtest,
			"world": world,
			"tick": tick,
			"hash": record.get("hash", ""),
			"state_hash": record.get("state_hash", ""),
		}
		var branch_path := directory.path_join("branch-%d.json" % playtest)
		var handle := FileAccess.open(branch_path, FileAccess.WRITE)
		handle.store_string(JSON.stringify(branch, "  ", true))
		handle.close()
		var restored := _restore(pack, header, keys, world, branch_path)
		branches.append({
			"playtest": playtest,
			"tick": tick,
			"branch": branch_path,
			"restored": restored["ok"],
			"reason": restored.get("reason", ""),
		})
	return branches


func _restore(pack, header: Dictionary, keys: Dictionary, world: String, branch_path: String) -> Dictionary:
	var text := FileAccess.get_file_as_string(branch_path)
	var branch: Variant = JSON.parse_string(text)
	if typeof(branch) != TYPE_DICTIONARY:
		return {"ok": false, "reason": "branch is not JSON"}
	var key := _tick_key(world, int(branch.get("tick", -1)))
	if not keys.has(key):
		return {"ok": false, "reason": "branch tick is not in the pack"}
	var record: Variant = _record(pack, header, keys[key])
	if typeof(record) != TYPE_DICTIONARY:
		return {"ok": false, "reason": "branch record is unreadable"}
	if String(record.get("hash", "")) != String(branch.get("hash", "")):
		return {"ok": false, "reason": "hash mismatch"}
	if String(record.get("state_hash", "")) != String(branch.get("state_hash", "")):
		return {"ok": false, "reason": "state mismatch"}
	return {"ok": true}


func _receipt(receipt: Dictionary, out_path: String) -> void:
	var text := JSON.stringify(receipt, "  ", true)
	print(text)
	if out_path == "":
		return
	DirAccess.make_dir_recursive_absolute(out_path.get_base_dir())
	var handle := FileAccess.open(out_path, FileAccess.WRITE)
	if handle == null:
		push_error("cannot write %s" % out_path)
		return
	handle.store_string(text + "\n")
	handle.close()


static func _crc32(data: PackedByteArray) -> int:
	var table: Array = []
	for index in 256:
		var value := index
		for _bit in 8:
			value = ((value >> 1) ^ 0xEDB88320) if (value & 1) else (value >> 1)
		table.append(value)
	var crc := 0xFFFFFFFF
	for byte in data:
		crc = (crc >> 8) ^ table[(crc ^ byte) & 0xFF]
	return crc ^ 0xFFFFFFFF
