"""Portrait-only patch boundaries and one-file atomic delivery regression."""
from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools import battle_reincar_delivery as delivery
from tools import battle_reincar_patch as repair
from tools import audit_battle_vfx as audit


class PortraitScopeTests(unittest.TestCase):
    def fixture(self):
        objects = {}
        serial = 20000

        def add(pid, kind, value):
            objects[pid] = SimpleNamespace(type=SimpleNamespace(name=kind), value=value)

        def go(pid, name, parent):
            nonlocal serial
            serial += 1
            add(pid, "GameObject", dict(m_Name=name, m_IsActive=0))
            add(serial, "Transform", dict(m_GameObject=dict(m_PathID=pid), m_Father=dict(m_PathID=parent)))
            return serial

        for side, root, prefab in (("L", 2724, 1181), ("R", 2299, 1182)):
            parent = go(prefab, f"btl_Chara_{side}_001", 0)
            parent = go(prefab + 500, f"chara_{side}_001_A", parent)
            parent = go(root, f"Reincar_eff_{side}", parent)
            serial += 1
            add(serial, "ParticleSystem", dict(m_GameObject=dict(m_PathID=root)))
            for child in sorted(repair.CHILDREN):
                serial += 1
                gid = serial
                go(gid, child, parent)
                serial += 1
                add(serial, "ParticleSystem", dict(m_GameObject=dict(m_PathID=gid)))
        # Identical child names under an independent prefab must survive.
        parent = go(2399, "eff_Reincar_0001", 0)
        for child in sorted(repair.CHILDREN):
            serial += 1
            gid = serial
            go(gid, child, parent)
            serial += 1
            add(serial, "ParticleSystem", dict(m_GameObject=dict(m_PathID=gid)))
        return SimpleNamespace(objects=objects)

    def test_exact_twelve_children_excludes_roots_and_standalone_prefab(self):
        sf = self.fixture()
        before = deepcopy(sf)
        with patch.object(repair, "read_tree", side_effect=lambda obj: (obj.value, 0)):
            targets = repair.portrait_particles(sf)
        self.assertEqual(len(targets), 12)
        self.assertEqual({path.rsplit("/", 1)[-1] for path in targets.values()}, repair.CHILDREN)
        self.assertTrue(all("/Reincar_eff_" in path for path in targets.values()))
        self.assertEqual(sf, before)

    def test_missing_particle_or_moved_halo_fails_closed(self):
        for moved in (False, True):
            sf = self.fixture()
            if moved:
                sf.objects[2724].value["m_Name"] = "Moved_Reincar_eff_L"
            else:
                del sf.objects[next(pid for pid, obj in sf.objects.items() if obj.type.name == "ParticleSystem"
                                    and obj.value["m_GameObject"]["m_PathID"] not in {2724, 2299})]
            with patch.object(repair, "read_tree", side_effect=lambda obj: (obj.value, 0)), self.assertRaises((ValueError, KeyError)):
                repair.portrait_particles(sf)

    def test_only_two_switches_change_and_loop_colors_and_active_are_preserved(self):
        value = dict(playOnAwake=True, looping=True, m_IsActive=0, EmissionModule=dict(enabled=True, rate=50),
                     InitialModule=dict(color=dict(rgba=0x8100f4ff)))
        before = deepcopy(value)
        repair.disable_emitter(value)
        self.assertIs(value["playOnAwake"], False)
        self.assertIs(value["EmissionModule"]["enabled"], False)
        value["playOnAwake"] = value["EmissionModule"]["enabled"] = True
        self.assertEqual(value, before)

    def test_patch_rejects_any_unpinned_bundle_before_parsing(self):
        with self.assertRaisesRegex(ValueError, "preimage"):
            repair.repair(b"untrusted bundle")

    def test_existing_color_audit_allows_only_both_portrait_switches(self):
        nodes = [SimpleNamespace(m_Level=0, m_Type="ParticleSystem", m_Name="Base", m_ByteSize=-1)]
        original = dict(m_GameObject=dict(m_PathID=42), playOnAwake=True, looping=True,
                        EmissionModule=dict(enabled=True, rate=50))
        pids = (1181, 1182, 2724, 2299)
        def sf(value):
            return SimpleNamespace(objects={pid: SimpleNamespace(value=value, type=SimpleNamespace(name="ParticleSystem"),
                                        get_typetree_nodes=lambda: nodes) for pid in pids}, header=SimpleNamespace(endian="<"))
        actual = deepcopy(original)
        actual["playOnAwake"] = actual["EmissionModule"]["enabled"] = False
        with patch.object(audit, "read_tree", side_effect=lambda obj: (obj.value, 0)), patch.object(
                audit, "hierarchy", return_value={42: "btl_Chara_L_001/chara_L_001_A/Reincar_eff_L/Particlefire"}):
            self.assertEqual(audit.audit_pair(sf(original), sf(actual))["issues"], [])
            for field in ("playOnAwake", "looping"):
                bad = deepcopy(actual)
                bad[field] = not bad[field]
                with self.assertRaisesRegex(ValueError, "non-color particle data"):
                    audit.audit_pair(sf(original), sf(bad))
        with patch.object(audit, "read_tree", side_effect=lambda obj: (obj.value, 0)), patch.object(
                audit, "hierarchy", return_value={42: "eff_Reincar_0001/Particlefire"}), self.assertRaises(ValueError):
            audit.audit_pair(sf(original), sf(actual))


class AtomicDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.offline, self.target = self.root / "delivery", self.root / "target"
        self.before, self.after = b"PR152", b"twelve emitters disabled"
        self.addCleanup(patch.stopall)
        original_audit = b"original independent audit"
        patch.object(delivery, "BASE_SHA256", delivery.sha(self.before)).start()
        patch.object(delivery, "ORIGINAL_AUDIT", delivery.sha(original_audit)).start()
        for base, data in ((self.offline, self.after), (self.offline / "previous", self.before), (self.target, self.before)):
            p = base / delivery.RELATIVE
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
        evidence = dict(schema="battle-reincar-audit-v1", baseline_sha256=delivery.BASE_SHA256,
                        candidate_sha256=delivery.sha(self.after), original_audit_sha256=delivery.ORIGINAL_AUDIT,
                        issues=[], objects=12551, unchanged_objects=12539, particle_systems=360,
                        unchanged_particle_systems=348, changed_serialized_bytes=24,
                        metadata_and_other_bytes_identical=True, managed_native_signatures_unchanged=1608,
                        rsx_count=0, forbidden_managed_labels=0, uncorrected_color32=0,
                        preserved_color32_objects=327, preserved_color32_corrections=770, dangling_local_references=0,
                        targets=[dict(path_id=pid, playOnAwake=False, emission_enabled=False) for pid in
                                 (10293, 10353, 10412, 10456, 10497, 10521, 10544, 10522, 10498, 10457, 10413, 10354)])
        delivery.dump(self.offline / "reincar-audit.json", evidence)
        (self.offline / "original-vfx-audit.json").write_bytes(original_audit)
        self.manifest = dict(schema="battle-reincar-delivery-v1", files=[dict(runtime_path=delivery.RELATIVE,
            bytes=len(self.after), sha256=delivery.sha(self.after), previous=dict(bytes=len(self.before),
            sha256=delivery.BASE_SHA256), rollback="restore")], audit_sha256=delivery.sha((self.offline / "reincar-audit.json").read_bytes()),
            bgm_unchanged={k: dict(sha256=v) for k, v in delivery.BGM.items()})
        self.save()

    def save(self):
        delivery.dump(self.offline / delivery.MANIFEST, self.manifest)

    def test_install_and_rollback_preserve_all_other_files(self):
        sentinel = self.target / "assets/pc/bundles/bgm/OST-sentinel"
        sentinel.parent.mkdir(parents=True)
        sentinel.write_bytes(b"lossless untouched")
        for rollback, data in ((False, self.after), (True, self.before)):
            result = delivery.sync(self.offline, self.target, rollback=rollback)
            self.assertEqual(result["files"], 1)
            self.assertEqual((self.target / delivery.RELATIVE).read_bytes(), data)
            self.assertEqual(sentinel.read_bytes(), b"lossless untouched")
        self.assertEqual(len(list(self.target.rglob(".battle-reincar-*"))), 0)

    def test_install_and_rollback_drift_refuse_without_writes(self):
        target = self.target / delivery.RELATIVE
        for rollback in (False, True):
            target.write_bytes(b"later user change")
            with self.assertRaisesRegex(ValueError, "preimage drift"):
                delivery.sync(self.offline, self.target, rollback=rollback)
            self.assertEqual(target.read_bytes(), b"later user change")
            self.assertEqual(len(list(self.target.rglob(".battle-reincar-*"))), 0)

    def test_atomic_replace_failure_keeps_old_bytes_and_cleans_temporary(self):
        with patch.object(delivery.os, "replace", side_effect=OSError("disk fault")), self.assertRaises(OSError):
            delivery.sync(self.offline, self.target)
        self.assertEqual((self.target / delivery.RELATIVE).read_bytes(), self.before)
        self.assertEqual(len(list(self.target.rglob(".battle-reincar-*"))), 0)

    def test_payload_changed_after_verify_is_not_installed(self):
        verify = delivery.verify
        def mutate(root):
            manifest = verify(root)
            (root / delivery.RELATIVE).write_bytes(b"changed after verify")
            return manifest
        with patch.object(delivery, "verify", side_effect=mutate), self.assertRaisesRegex(ValueError, "payload changed"):
            delivery.sync(self.offline, self.target)
        self.assertEqual((self.target / delivery.RELATIVE).read_bytes(), self.before)
        self.assertEqual(len(list(self.target.rglob(".battle-reincar-*"))), 0)

    def test_change_during_staging_is_preserved(self):
        fsync = delivery.os.fsync
        def mutate(fd):
            fsync(fd)
            (self.target / delivery.RELATIVE).write_bytes(b"concurrent change")
        with patch.object(delivery.os, "fsync", side_effect=mutate), self.assertRaisesRegex(ValueError, "while staging"):
            delivery.sync(self.offline, self.target)
        self.assertEqual((self.target / delivery.RELATIVE).read_bytes(), b"concurrent change")

    def test_exact_allowlist_prevents_traversal_and_extra_targets(self):
        for rel in ("../escape", "assets/pc/bundles/bgm/extra"):
            self.manifest["files"][0]["runtime_path"] = rel
            self.save()
            with self.assertRaisesRegex(ValueError, "allowlist"):
                delivery.verify(self.offline)

    def test_corrupt_backup_payload_or_audit_refuses(self):
        for path in (self.offline / "previous" / delivery.RELATIVE, self.offline / delivery.RELATIVE,
                     self.offline / "reincar-audit.json", self.offline / "original-vfx-audit.json"):
            before = path.read_bytes()
            path.write_bytes(b"{}")
            with self.assertRaises(ValueError):
                delivery.verify(self.offline)
            path.write_bytes(before)

    def test_rebound_report_wrong_bundle_and_enabled_emitter_refuse(self):
        path = self.offline / "reincar-audit.json"
        original = json.loads(path.read_bytes())
        for kind in ("bundle", "flag", "findings"):
            evidence = deepcopy(original)
            if kind == "bundle":
                evidence["candidate_sha256"] = "different"
            elif kind == "flag":
                evidence["targets"][0]["emission_enabled"] = True
            else:
                evidence["issues"] = ["RSX"]
            delivery.dump(path, evidence)
            self.manifest["audit_sha256"] = delivery.sha(path.read_bytes())
            self.save()
            with self.assertRaises(ValueError):
                delivery.verify(self.offline)


class RealDeliveryTests(unittest.TestCase):
    def test_real_delivery_roundtrip_and_preimage_refusal(self):
        configured = os.environ.get("ONISOUL_BATTLE_REINCAR_DELIVERY")
        if not configured:
            self.skipTest("set ONISOUL_BATTLE_REINCAR_DELIVERY to the offline delivery")
        root = Path(configured)
        manifest = delivery.verify(root)
        proof = dict(candidate_sha256=manifest["files"][0]["sha256"], steps=[])
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp)
            path = target / delivery.RELATIVE
            path.parent.mkdir(parents=True)
            old = (root / "previous" / delivery.RELATIVE).read_bytes()
            path.write_bytes(old)
            bgms = os.environ.get("ONISOUL_BATTLE_REINCAR_BGM_ROOT")
            if bgms:
                for key, expected in delivery.BGM.items():
                    source = Path(bgms) / (key + ".unity3d")
                    self.assertEqual(delivery.sha(source.read_bytes()), expected)
                    dest = target / "assets/pc/bundles/bgm" / source.name
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(source, dest)
            def inventory():
                return {p.relative_to(target).as_posix(): delivery.sha(p.read_bytes())
                        for p in target.rglob("*") if p.is_file()}
            initial = inventory()
            def run(command):
                result = subprocess.run([sys.executable, "-S", str(root / "tools/battle_reincar_delivery.py"),
                                         command, "--delivery", str(root), "--target-root", str(target)],
                                        capture_output=True, text=True)
                proof["steps"].append(dict(command=command, returncode=result.returncode,
                                           stdout=result.stdout.strip(), stderr=result.stderr.strip()))
                return result.returncode
            self.assertEqual(run("install"), 0)
            self.assertEqual(delivery.sha(path.read_bytes()), manifest["files"][0]["sha256"])
            installed = inventory()
            self.assertEqual({k: v for k, v in installed.items() if k != delivery.RELATIVE},
                             {k: v for k, v in initial.items() if k != delivery.RELATIVE})
            self.assertEqual(run("rollback"), 0)
            self.assertEqual(path.read_bytes(), old)
            self.assertEqual(inventory(), initial)
            path.write_bytes(b"wrong preimage")
            drifted = inventory()
            self.assertNotEqual(run("install"), 0)
            self.assertEqual(path.read_bytes(), b"wrong preimage")
            self.assertEqual(inventory(), drifted)
            proof.update(install_exact_one_file=True, rollback_inventory_identical=True, preimage_refused_without_write=True,
                         bgm_unchanged={k: v for k, v in initial.items() if k != delivery.RELATIVE},
                         temporary_target_deleted_on_exit=True)
        if os.environ.get("ONISOUL_BATTLE_REINCAR_PROOF"):
            delivery.dump(Path(os.environ["ONISOUL_BATTLE_REINCAR_PROOF"]), proof)


class IndependentAuditRejectionTests(unittest.TestCase):
    def test_independent_scanner_rejects_one_enabled_switch_and_unrelated_raw_change(self):
        configured = os.environ.get("ONISOUL_BATTLE_REINCAR_DELIVERY")
        if not configured:
            self.skipTest("set ONISOUL_BATTLE_REINCAR_DELIVERY for real negative audit fixtures")
        import UnityPy
        from tools import audit_battle_reincar as independent
        from tools.port_ps3_quest_scene import pack
        root = Path(configured)
        data = (root / delivery.RELATIVE).read_bytes()
        bundle, = UnityPy.load(data).files.values()
        sf, = bundle.files.values()
        proof = json.loads((root / "reincar-audit.json").read_bytes())
        target = next(r for r in proof["targets"] if r["path_id"] == 10293)
        for kind in ("switch", "unrelated"):
            raw = bytearray(sf.reader.bytes)
            if kind == "switch":
                raw[sf.objects[10293].byte_start + target["changed_byte_offsets"][0]] = 1
                expected = "emitter still enabled"
            else:
                # The halo root's own non-looping ParticleSystem is protected.
                raw[sf.objects[10294].byte_start + target["changed_byte_offsets"][0]] ^= 1
                expected = "non-target raw object changed"
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                candidate = Path(tmp) / "invalid.unity3d"
                candidate.write_bytes(pack({sf.name: bytes(raw)}, data))
                with self.assertRaisesRegex(ValueError, expected):
                    independent.scan(root / "previous" / delivery.RELATIVE, candidate, root / "original-vfx-audit.json")


if __name__ == "__main__":
    unittest.main()
