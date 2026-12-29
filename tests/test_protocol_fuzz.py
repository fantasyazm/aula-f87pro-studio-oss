"""AULA F87 Pro 协议层确定性 Fuzz、边界长度、坏校验和、截断帧与并发序列化单测。

全程纯内存运行，零 hidapi / 无图形环境依赖，可在 ubuntu-latest 与 windows-latest 稳定复现。
"""

from __future__ import annotations

import concurrent.futures
import random
import unittest

from backend.keycodes import decode_slot, encode_slot
from backend.layout import (
    AMBIENT_SPEED_MAX,
    BRIGHTNESS_MAX,
    EFFECT_BY_HW,
    F87_KEYS,
    KEY_BY_MATRIX,
    SPEED_MAX,
)
from backend.mock_device import MockF87DeviceManager
from backend.protocol import (
    ALLOWED_WIRED_CMDS,
    ALLOWED_WIRED_OPCODES,
    ALLOWED_WIRELESS_CMDS,
    ALLOWED_WIRELESS_OPCODES,
    C_CMD_KEYMAP,
    C_CMD_LED,
    C_CMD_PALETTE,
    C_CMD_REALTIME,
    C_CMD_RESET,
    C_HEADER_LEN,
    C_READ_FLAG,
    C_REPORT_ID,
    C_REPORT_LEN,
    KEYMAP_BYTES,
    LAYER_SIGNATURE,
    LED_BLOCK_LEN,
    LED_MAGIC,
    LED_MATRIX_COUNT,
    PALETTE_COLORS,
    PALETTE_COUNT,
    PALETTE_LEN,
    W_CHUNK,
    W_CMD_LED,
    W_CMD_REALTIME,
    W_PACKET_LEN,
    W_READ_FLAG,
    W_REPORT_ID,
    WIRED_REALTIME_HEADER,
    assert_safe_wired_packet,
    assert_safe_wireless_packet,
    build_wired_realtime_frame,
    build_wireless_realtime_solid,
    parse_led_block,
    parse_palette,
    patch_led_block,
    patch_palette,
    sign_keymap,
    validate_led_block,
    wired_build_packets,
    wired_parse_reply,
    wireless_build_packet,
    wireless_checksum,
    wireless_parse_packet,
    wireless_read_request,
    wireless_split_write,
)

FUZZ_SEED = 20260405


class WirelessProtocolFuzzTest(unittest.TestCase):
    def test_deterministic_fuzz_valid_wireless_roundtrip_and_64b_padding(self) -> None:
        rng = random.Random(FUZZ_SEED)
        allowed_cmds = sorted(ALLOWED_WIRELESS_CMDS)
        for _ in range(250):
            cmd = rng.choice(allowed_cmds)
            total = rng.randint(1, 127)
            index = rng.randint(0, total - 1)
            sub = rng.randint(0, 15)
            chunk_len = rng.randint(0, W_CHUNK)
            chunk = bytes(rng.getrandbits(8) for _ in range(chunk_len))

            pkt = wireless_build_packet(cmd, total, index, sub, chunk)
            self.assertEqual(len(pkt), W_PACKET_LEN)
            assert_safe_wireless_packet(pkt)

            # 模拟底层 hid.read(64) 返回 64 字节缓冲（后 44 字节带任意填充噪声）
            tail_noise = bytes(rng.getrandbits(8) for _ in range(64 - W_PACKET_LEN))
            rep = wireless_parse_packet(pkt + tail_noise)
            self.assertIsNotNone(rep)
            assert rep is not None
            self.assertEqual(rep.cmd, cmd & 0x7F)
            self.assertEqual(rep.total, total)
            self.assertEqual(rep.index, index)
            self.assertEqual(rep.sub, sub)
            self.assertEqual(rep.data, chunk)
            self.assertEqual(rep.error, bool(cmd & 0x80))

    def test_wireless_bad_checksum_single_byte_corruption_rejected(self) -> None:
        rng = random.Random(FUZZ_SEED + 1)
        for _ in range(200):
            cmd = rng.choice(sorted(ALLOWED_WIRELESS_CMDS))
            chunk = bytes(rng.getrandbits(8) for _ in range(rng.randint(0, W_CHUNK)))
            pkt = bytearray(wireless_build_packet(cmd, 1, 0, rng.randint(0, 15), chunk))
            # 翻转校验和或任意前 19 字节中的一位（确保值真正发生变化）
            pos = rng.randint(0, 19)
            delta = rng.randint(1, 255)
            pkt[pos] = (pkt[pos] + delta) & 0xFF
            with self.assertRaises(ValueError):
                assert_safe_wireless_packet(pkt)
            self.assertIsNone(wireless_parse_packet(pkt))

    def test_wireless_truncated_oversized_and_bad_report_id_frames(self) -> None:
        rng = random.Random(FUZZ_SEED + 2)
        valid = wireless_build_packet(W_CMD_LED, 1, 0, 0, b"\x01\x02\x03")

        # 截断帧 (0..19 字节)
        for length in range(W_PACKET_LEN):
            trunc = valid[:length]
            with self.assertRaises(ValueError):
                assert_safe_wireless_packet(trunc)
            self.assertIsNone(wireless_parse_packet(trunc))

        # 超长帧 (21..64 字节) 不可直接作为发送报文通过安全闸门
        for extra in (1, 4, 20, 44):
            oversized = valid + bytes(extra)
            with self.assertRaises(ValueError):
                assert_safe_wireless_packet(oversized)

        # 非法 Report ID (0x00..0xFF 除 0x13)
        for rid in (0x00, 0x06, 0x12, 0x14, 0xFF):
            bad = bytearray(valid)
            bad[0] = rid
            bad[19] = wireless_checksum(bad)
            with self.assertRaises(ValueError):
                assert_safe_wireless_packet(bad)
            self.assertIsNone(wireless_parse_packet(bad))

        # 载荷超过 W_CHUNK (14B) 构造即拒
        for bad_len in (15, 16, 32, 64):
            with self.assertRaises(ValueError):
                wireless_build_packet(W_CMD_LED, 1, 0, 0, bytes(rng.getrandbits(8) for _ in range(bad_len)))

        # wireless_build_packet 字段越界或布尔值必须抛 ValueError（禁止静默截断）
        for bad_args in (
            (-1, 1, 0, 0),
            (256, 1, 0, 0),
            (True, 1, 0, 0),
            (W_CMD_LED, 0, 0, 0),
            (W_CMD_LED, 128, 0, 0),
            (W_CMD_LED, True, 0, 0),
            (W_CMD_LED, 1, -1, 0),
            (W_CMD_LED, 1, 256, 0),
            (W_CMD_LED, 1, 0, -1),
            (W_CMD_LED, 1, 0, 16),
        ):
            with self.assertRaises(ValueError, msg=f"非法组包参数 {bad_args} 必须抛 ValueError"):
                wireless_build_packet(*bad_args, b"")

        # wireless_parse_packet 遇到非法 payload 长度 len=15 (>14) 必须丢弃返回 None
        bad_len_pkt = bytearray(valid)
        bad_len_pkt[4] = (0 << 4) | 15
        bad_len_pkt[19] = wireless_checksum(bad_len_pkt)
        self.assertIsNone(wireless_parse_packet(bad_len_pkt))

    def test_wireless_exhaustive_opcode_whitelist_gate(self) -> None:
        # 独立硬编码期望集合，严禁镜像复制生产逻辑，防止循环断言掩盖闸门漏洞
        expected_allowed = frozenset({
            0x01, 0x41,  # W_CMD_KEYMAP 写/读
            0x04, 0x44,  # W_CMD_LED 写/读
            0x06,        # W_CMD_RESET（仅写，0x46 必拒）
            0x07,        # W_CMD_ONLINE（不置读标志，0x47 必拒）
            0x09, 0x49,  # W_CMD_PALETTE 写/读
            0x0A, 0x4A,  # W_CMD_STATUS 写/读
            0x88,        # W_CMD_REALTIME（仅写，0xC8 必拒）
        })
        self.assertEqual(ALLOWED_WIRELESS_OPCODES, expected_allowed)

        # 显式验证盲审检出的 3 个未定义无线读 opcode 必须被拦截
        for forbidden in (0x46, 0x47, 0xC8):
            pkt = wireless_build_packet(forbidden, 1, 0, 0, b"")
            with self.assertRaises(ValueError, msg=f"未定义无线读命令 0x{forbidden:02X} 必须被拦截"):
                assert_safe_wireless_packet(pkt)

        for opcode in range(256):
            pkt = wireless_build_packet(opcode, 1, 0, 0, b"")
            if opcode in expected_allowed:
                assert_safe_wireless_packet(pkt)
            else:
                with self.assertRaises(ValueError, msg=f"未授权无线命令 0x{opcode:02X} 必须被拦截"):
                    assert_safe_wireless_packet(pkt)

    def test_wireless_split_write_boundary_lengths_and_reassembly(self) -> None:
        rng = random.Random(FUZZ_SEED + 3)
        lengths = [0, 1, 13, 14, 15, 27, 28, 29, 64, 127, 128, 490, 512]
        lengths.extend(rng.randint(0, 520) for _ in range(30))
        for n in lengths:
            payload = bytes(rng.getrandbits(8) for _ in range(n))
            sub = rng.randint(0, 15)
            pkts = wireless_split_write(W_CMD_LED, sub, payload)
            expected_count = max(1, (n + W_CHUNK - 1) // W_CHUNK)
            self.assertEqual(len(pkts), expected_count)

            reassembled = bytearray()
            for idx, pkt in enumerate(pkts):
                assert_safe_wireless_packet(pkt)
                rep = wireless_parse_packet(pkt)
                self.assertIsNotNone(rep)
                assert rep is not None
                self.assertEqual(rep.index, idx)
                self.assertEqual(rep.total, expected_count)
                self.assertEqual(rep.sub, sub)
                reassembled.extend(rep.data)
            self.assertEqual(bytes(reassembled), payload)

        # 读请求报文同样受安全闸门保护
        for cmd in (0x01, 0x04, 0x09, 0x0A):
            req = wireless_read_request(cmd, sub=1, use_read_flag=True)
            assert_safe_wireless_packet(req)


class WiredProtocolFuzzTest(unittest.TestCase):
    def test_wired_boundary_lengths_truncation_and_header_validation(self) -> None:
        rng = random.Random(FUZZ_SEED + 10)
        led_valid = bytearray(LED_BLOCK_LEN)
        led_valid[-2:] = LED_MAGIC
        pkt_valid = wired_build_packets(C_CMD_LED, 0, LED_BLOCK_LEN, bytes(led_valid))[0]
        assert_safe_wired_packet(pkt_valid)

        # 截断与超长包均被 assert_safe_wired_packet 拒绝
        for bad_len in (0, 1, 7, 8, 64, 128, 511, 512, 519, 521, 1024):
            buf = bytes(rng.getrandbits(8) for _ in range(bad_len))
            with self.assertRaises(ValueError):
                assert_safe_wired_packet(buf)

        # 非法 Report ID 拒绝
        bad_rid = bytearray(pkt_valid)
        bad_rid[0] = 0x13
        with self.assertRaises(ValueError):
            assert_safe_wired_packet(bad_rid)

        # wired_parse_reply 面对截断、错误 Report ID / cmd / sub 必须返回 None
        self.assertIsNone(wired_parse_reply(pkt_valid[:C_HEADER_LEN + LED_BLOCK_LEN - 1], C_CMD_LED, 0, LED_BLOCK_LEN))
        self.assertIsNone(wired_parse_reply(bad_rid, C_CMD_LED, 0, LED_BLOCK_LEN))
        self.assertIsNone(wired_parse_reply(pkt_valid, C_CMD_KEYMAP, 0, LED_BLOCK_LEN))
        self.assertIsNone(wired_parse_reply(pkt_valid, C_CMD_LED, 1, LED_BLOCK_LEN))
        self.assertEqual(wired_parse_reply(pkt_valid, C_CMD_LED, 0, LED_BLOCK_LEN), bytes(led_valid))

    def test_wired_exhaustive_opcode_whitelist_and_realtime_header_tamper(self) -> None:
        # 独立硬编码期望集合，严禁镜像复制生产位掩码逻辑
        expected_allowed = frozenset({
            0x03, 0x83,  # C_CMD_KEYMAP 写/读
            0x04, 0x84,  # C_CMD_LED 写/读
            0x08,        # C_CMD_REALTIME（仅写，0x88 必拒且不得绕过实时帧头校验）
            0x0A, 0x8A,  # C_CMD_PALETTE 写/读
            0x11,        # C_CMD_RESET（仅写，0x91 必拒）
        })
        self.assertEqual(ALLOWED_WIRED_OPCODES, expected_allowed)

        # 显式验证盲审检出的 2 个未定义有线读 opcode (0x88/0x91) 必须被拦截
        for forbidden in (0x88, 0x91):
            pkt = wired_build_packets(forbidden, 0, 16, bytes(16))[0]
            with self.assertRaises(ValueError, msg=f"未定义有线读命令 0x{forbidden:02X} 必须被拦截"):
                assert_safe_wired_packet(pkt)

        led_valid = bytearray(LED_BLOCK_LEN)
        led_valid[-2:] = LED_MAGIC
        for opcode in range(256):
            if opcode == C_CMD_REALTIME:
                pkt = build_wired_realtime_frame({0: (10, 20, 30)})
            elif opcode == C_CMD_LED:
                pkt = wired_build_packets(opcode, 0, LED_BLOCK_LEN, bytes(led_valid))[0]
            else:
                pkt = wired_build_packets(opcode, 0, 16, bytes(16))[0]
            if opcode in expected_allowed:
                assert_safe_wired_packet(pkt)
            else:
                with self.assertRaises(ValueError, msg=f"未授权有线命令 0x{opcode:02X} 必须被拦截"):
                    assert_safe_wired_packet(pkt)

        # 破坏有线实时帧 8 字节固定头的任意字节都必须拒绝
        rt_ok = build_wired_realtime_frame({0: (255, 128, 0)})
        assert_safe_wired_packet(rt_ok)
        for header_idx in range(1, 8):
            tampered = bytearray(rt_ok)
            tampered[header_idx] ^= 0x01
            with self.assertRaises(ValueError):
                assert_safe_wired_packet(tampered)

        # 有线 0x04 LED 写包破坏末尾 5A A5 签名必拒
        for sig_off in (8 + LED_BLOCK_LEN - 2, 8 + LED_BLOCK_LEN - 1):
            bad_led = bytearray(wired_build_packets(C_CMD_LED, 0, LED_BLOCK_LEN, bytes(led_valid))[0])
            bad_led[sig_off] ^= 0xFF
            with self.assertRaises(ValueError):
                assert_safe_wired_packet(bad_led)

    def test_wired_multi_packet_split_and_reassembly(self) -> None:
        rng = random.Random(FUZZ_SEED + 11)
        for length in (0, 1, 64, 511, 512, 513, 1024, 1500):
            data = bytes(rng.getrandbits(8) for _ in range(length))
            pkts = wired_build_packets(C_CMD_KEYMAP, 1, length, data)
            expected = max(1, (length + 512 - 1) // 512)
            self.assertEqual(len(pkts), expected)
            out = bytearray()
            for idx, pkt in enumerate(pkts):
                assert_safe_wired_packet(pkt)
                self.assertEqual(pkt[4], expected)
                self.assertEqual(pkt[5], idx)
                chunk_size = int.from_bytes(pkt[6:8], "little")
                parsed = wired_parse_reply(pkt, C_CMD_KEYMAP, 1, chunk_size)
                self.assertIsNotNone(parsed)
                assert parsed is not None
                out.extend(parsed)
            self.assertEqual(bytes(out), data)

    def test_realtime_frames_clamp_out_of_range_rgb_and_ignore_invalid_matrix(self) -> None:
        rng = random.Random(FUZZ_SEED + 12)
        rgb_map: dict[int, tuple[int, int, int]] = {
            -10: (100, 100, 100),
            -1: (255, 255, 255),
            0: (-500, 300, 128),
            LED_MATRIX_COUNT - 1: (9999, -1, 0),
            LED_MATRIX_COUNT: (200, 200, 200),
            999: (255, 0, 255),
        }
        for _ in range(50):
            rgb_map[rng.randint(-5, LED_MATRIX_COUNT + 5)] = (
                rng.randint(-300, 600),
                rng.randint(-300, 600),
                rng.randint(-300, 600),
            )
        wired = build_wired_realtime_frame(rgb_map)
        self.assertEqual(len(wired), C_REPORT_LEN)
        self.assertEqual(wired[:8], WIRED_REALTIME_HEADER)
        assert_safe_wired_packet(wired)
        # 确认被钳位到 [0, 255]
        r0, g0, b0 = rgb_map[0]
        self.assertEqual(tuple(wired[8:11]), (max(0, min(255, r0)), max(0, min(255, g0)), max(0, min(255, b0))))

        for r, g, b in ((-999, 0, 999), (256, -1, 128), (0, 255, 0)):
            wl = build_wireless_realtime_solid(r, g, b)
            assert_safe_wireless_packet(wl)
            self.assertEqual(tuple(wl[5:8]), (max(0, min(255, r)), max(0, min(255, g)), max(0, min(255, b))))


class PayloadCodecFuzzTest(unittest.TestCase):
    def test_led_block_fuzz_preserves_unknown_bytes_and_rejects_corrupted(self) -> None:
        rng = random.Random(FUZZ_SEED + 20)
        valid_effects = sorted(EFFECT_BY_HW.keys())
        # 未知保留字节偏移集合（patch_led_block 绝不可破坏）
        preserved_offsets = [0, 1, 2, 3, 4, 5, 6, 7, 8, 11, 12, 13, 14, 16, 17, 22, 23, 25, 26, 32, 40, 57, 100, 125]

        for _ in range(150):
            orig = bytearray(rng.getrandbits(8) for _ in range(LED_BLOCK_LEN))
            orig[-2:] = LED_MAGIC
            orig_bytes = bytes(orig)
            ef = rng.choice(valid_effects)
            patched = patch_led_block(
                orig_bytes,
                effect_hw=ef,
                brightness=rng.randint(-5, 20),
                speed=rng.randint(-5, 20),
                color_index=rng.randint(-5, 20),
                win_lock=bool(rng.randint(0, 1)),
                side_mode=rng.randint(-3, 10),
                side_color=rng.randint(-3, 15),
                side_brightness=rng.randint(-3, 15),
                side_speed=rng.randint(-3, 10),
                ambient_mode=rng.randint(-3, 10),
                ambient_color=rng.randint(-3, 15),
                ambient_brightness=rng.randint(-3, 15),
                ambient_speed=rng.randint(-3, 10),
                os_mode=rng.randint(-3, 10),
                sleep_seconds=rng.randint(-120, 3600),
            )
            self.assertTrue(validate_led_block(patched))
            for off in preserved_offsets:
                self.assertEqual(patched[off], orig_bytes[off], msg=f"保留字节偏移 {off} 被意外改写")

            parsed = parse_led_block(patched)
            self.assertEqual(parsed["effect_hw"], ef)
            self.assertTrue(0 <= parsed["brightness"] <= BRIGHTNESS_MAX)
            self.assertTrue(0 <= parsed["speed"] <= SPEED_MAX)
            self.assertTrue(0 <= parsed["color_index"] <= 7)
            self.assertTrue(0 <= parsed["side_mode"] <= 3)
            self.assertTrue(0 <= parsed["side_speed"] <= AMBIENT_SPEED_MAX)
            self.assertTrue(0 <= parsed["ambient_mode"] <= 4)
            self.assertTrue(0 <= parsed["ambient_speed"] <= AMBIENT_SPEED_MAX)
            self.assertTrue(0 <= parsed["os_mode"] <= 2)

        # 截断/超长/坏签名 LED 块必拒
        for bad_len in (0, 64, 127, 129, 256):
            bad_block = bytes(bad_len)
            self.assertFalse(validate_led_block(bad_block))
            with self.assertRaises(ValueError):
                parse_led_block(bad_block)
            with self.assertRaises(ValueError):
                patch_led_block(bad_block, brightness=2)

        bad_sig = bytearray(LED_BLOCK_LEN)
        bad_sig[-2:] = b"\x5a\xa4"
        with self.assertRaises(ValueError):
            parse_led_block(bytes(bad_sig))
        with self.assertRaises(ValueError):
            patch_led_block(bytes(bad_sig), brightness=2)

        # 非法 effect_hw 必拒
        good_block = bytearray(LED_BLOCK_LEN)
        good_block[-2:] = LED_MAGIC
        for invalid_ef in (-1, 19, 20, 22, 31, 33, 99, 255):
            with self.assertRaises(ValueError):
                patch_led_block(bytes(good_block), effect_hw=invalid_ef)

    def test_palette_and_keymap_slot_boundary_fuzz(self) -> None:
        rng = random.Random(FUZZ_SEED + 21)
        pal = bytes(rng.getrandbits(8) for _ in range(PALETTE_LEN))
        for _ in range(80):
            hw = rng.randint(0, PALETTE_COUNT - 1)
            cidx = rng.randint(0, PALETTE_COLORS - 1)
            r, g, b = rng.randint(0, 255), rng.randint(0, 255), rng.randint(0, 255)
            hex_c = f"#{r:02x}{g:02x}{b:02x}"
            updated = patch_palette(pal, hw, cidx, hex_c)
            self.assertEqual(len(updated), PALETTE_LEN)
            self.assertEqual(parse_palette(updated)[hw][cidx], hex_c)

        # 截断调色板、越界索引与非法色值必拒
        for bad_len in (0, 100, PALETTE_LEN - 1):
            with self.assertRaises(ValueError):
                parse_palette(bytes(bad_len))
            with self.assertRaises(ValueError):
                patch_palette(bytes(bad_len), 0, 0, "#ffffff")

        for hw, cidx in ((-1, 0), (PALETTE_COUNT, 0), (0, -1), (0, PALETTE_COLORS)):
            with self.assertRaises(ValueError):
                patch_palette(pal, hw, cidx, "#ffffff")

        for bad_hex in ("", "#fff", "#12345", "#1234567", "#GGGGGG", "not-a-color"):
            with self.assertRaises(ValueError):
                patch_palette(pal, 1, 0, bad_hex)

        # Keymap sign_keymap 边界长度始终严格输出 512B + 尾部签名
        for n in (0, 1, 4, 507, 508, 512, 600):
            raw = bytes(rng.getrandbits(8) for _ in range(n))
            signed = sign_keymap(raw)
            self.assertEqual(len(signed), KEYMAP_BYTES)
            self.assertEqual(signed[-4:], LAYER_SIGNATURE)

        # 4B 键槽编码越界与非法类型必拒（统一抛 ValueError，绝不泄漏 TypeError）
        for bad_spec in (
            "not-a-dict",
            {"kind": 123},
            {"kind": "unknown"},
            {"kind": "key", "usage": None},
            {"kind": "key", "mods": None},
            {"kind": "key", "usage": []},
            {"kind": "key", "usage": True},
            {"kind": "key", "usage": 256},
            {"kind": "key", "mods": -1},
            {"kind": "consumer", "usage": []},
            {"kind": "consumer", "usage": None},
            {"kind": "consumer", "usage": 0x10000},
            {"kind": "mouse", "button": None},
            {"kind": "mouse", "button": {}},
            {"kind": "mouse", "button": 256},
            {"kind": "macro", "count": None},
            {"kind": "macro", "macro_index": []},
            {"kind": "macro", "count": 0},
            {"kind": "macro", "macro_index": 32},
            {"kind": "macro", "macro_mode": "invalid"},
            {"kind": "raw", "raw": [1, 2, 3]},
            {"kind": "raw", "raw": [1, 2, 3, 4, 5]},
            {"kind": "raw", "raw": [True, 0, 0, 0]},
            {"kind": "raw", "raw": [-1, 0, 0, 0]},
            {"kind": "raw", "raw": [256, 0, 0, 0]},
            {"kind": "special", "raw": ["xx", 0, 0, 0]},
        ):
            with self.assertRaises(ValueError, msg=f"非法键槽 {bad_spec!r} 必须抛 ValueError"):
                encode_slot(bad_spec)  # type: ignore[arg-type]

        # 确定性随机 4B 原始槽解码永不崩溃且保持 4B 结构
        for _ in range(200):
            raw4 = bytes(rng.getrandbits(8) for _ in range(4))
            dec = decode_slot(raw4)
            self.assertEqual(len(dec["raw"]), 4)
            self.assertEqual(len(dec["hex"]), 8)


class ConcurrentSerializationTest(unittest.TestCase):
    def test_concurrent_protocol_encode_decode_and_mock_device_consistency(self) -> None:
        dev = MockF87DeviceManager(mode="wireless", battery=80)
        valid_effects = [0, 1, 2, 3, 4, 5, 10, 21]
        safe_matrices = [k.matrix for k in F87_KEYS if k.matrix != 59]

        def worker(tid: int) -> int:
            rng = random.Random(FUZZ_SEED + 100 + tid)
            ops = 0
            for _ in range(40):
                # 1. 纯协议编解码并发校验
                led_raw = bytearray(LED_BLOCK_LEN)
                led_raw[-2:] = LED_MAGIC
                patched = patch_led_block(
                    bytes(led_raw),
                    effect_hw=rng.choice(valid_effects),
                    brightness=rng.randint(0, BRIGHTNESS_MAX),
                    speed=rng.randint(0, SPEED_MAX),
                    color_index=rng.randint(0, 7),
                )
                wl_pkts = wireless_split_write(W_CMD_LED, 0, patched)
                rebuilt = bytearray()
                for pkt in wl_pkts:
                    assert_safe_wireless_packet(pkt)
                    rep = wireless_parse_packet(pkt)
                    self.assertIsNotNone(rep)
                    assert rep is not None
                    rebuilt.extend(rep.data)
                self.assertEqual(bytes(rebuilt), patched)

                wired_pkt = wired_build_packets(C_CMD_LED, 0, LED_BLOCK_LEN, patched)[0]
                assert_safe_wired_packet(wired_pkt)
                self.assertEqual(wired_parse_reply(wired_pkt, C_CMD_LED, 0, LED_BLOCK_LEN), patched)

                # 2. Mock 设备管理器并发读写与实时帧推流校验
                action = rng.randint(0, 4)
                if action == 0:
                    dev.update_lighting_and_settings(
                        effect_hw=rng.choice(valid_effects),
                        brightness=rng.randint(0, BRIGHTNESS_MAX),
                        speed=rng.randint(0, SPEED_MAX),
                    )
                elif action == 1:
                    m = rng.choice(safe_matrices)
                    dev.set_keymap_entries(1, {str(m): {"kind": "key", "mods": 0x01, "usage": 0x06}})
                elif action == 2:
                    dev.ensure_palette_color(1, rng.randint(0, 6), f"#{rng.randint(0, 0xFFFFFF):06x}")
                elif action == 3:
                    dev.send_realtime_buffer((rng.randint(0, 255), rng.randint(0, 255), rng.randint(0, 255)))
                else:
                    snap = dev.read_full_state(force_refresh=False)
                    self.assertIn("connection", snap)
                    self.assertIn("lighting", snap)
                    self.assertEqual(len(snap["keymaps"]["0"]), len(KEY_BY_MATRIX))
                ops += 1
            return ops

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            futures = [pool.submit(worker, i) for i in range(8)]
            total_ops = sum(f.result() for f in futures)

        self.assertEqual(total_ops, 320)
        # 并发压力后所有内部二进制块签名与 Fn 保护必须完好无损
        self.assertTrue(validate_led_block(dev._raw_led))
        self.assertEqual(dev._raw_keymaps[0][-4:], LAYER_SIGNATURE)
        self.assertEqual(dev._raw_keymaps[1][-4:], LAYER_SIGNATURE)
        self.assertEqual(dev.read_keymaps()["0"]["59"]["kind"], "fn")


if __name__ == "__main__":
    unittest.main()
