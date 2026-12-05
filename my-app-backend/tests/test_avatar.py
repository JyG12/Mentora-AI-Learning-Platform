import io
import unittest
from unittest import mock

from flask import Flask, g

import auth
import storage

USER = "auth0|u1"
BASE = "https://x.supabase.co/storage/v1/object/public/avatars"
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 100
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100
WEBP = b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"\x00" * 100


class SniffImageType(unittest.TestCase):
    def test_the_three_accepted_types(self):
        self.assertEqual(storage.sniff_image_type(JPEG), "image/jpeg")
        self.assertEqual(storage.sniff_image_type(PNG), "image/png")
        self.assertEqual(storage.sniff_image_type(WEBP), "image/webp")

    def test_anything_else_is_not_an_image(self):
        self.assertIsNone(storage.sniff_image_type(b"%PDF-1.7"))
        self.assertIsNone(storage.sniff_image_type(b"GIF89a"))
        self.assertIsNone(storage.sniff_image_type(b""))


class AvatarStorage(unittest.TestCase):
    def setUp(self):
        self.bucket = mock.MagicMock()
        self.bucket.get_public_url.side_effect = lambda path: f"{BASE}/{path}"
        db = mock.MagicMock()
        db.storage.from_.return_value = self.bucket
        p = mock.patch.object(storage, "get_supabase_admin", return_value=db)
        p.start()
        self.addCleanup(p.stop)

    def test_each_upload_gets_a_new_name_under_the_users_folder(self):
        first = storage.upload_avatar(USER, JPEG, "image/jpeg")
        second = storage.upload_avatar(USER, PNG, "image/png")
        self.assertNotEqual(first, second)
        self.assertRegex(first, rf"^{BASE}/auth0_u1/[0-9a-f-]{{36}}\.jpg$")
        self.assertTrue(second.endswith(".png"))
        options = self.bucket.upload.call_args_list[1].args[2]
        self.assertEqual(options["content-type"], "image/png")

    def test_delete_removes_the_object_behind_the_url(self):
        storage.delete_avatar(USER, f"{BASE}/auth0_u1/abc.jpg")
        self.bucket.remove.assert_called_once_with(["auth0_u1/abc.jpg"])

    def test_delete_leaves_other_users_and_foreign_urls_alone(self):
        storage.delete_avatar(USER, f"{BASE}/auth0_u2/abc.jpg")
        storage.delete_avatar(USER, "https://example.com/me.jpg")
        storage.delete_avatar(USER, None)
        self.bucket.remove.assert_not_called()


class AvatarRoutes(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.db = mock.MagicMock()
        self.update = self.db.table.return_value.update
        self.update.return_value.eq.return_value.execute.side_effect = lambda: mock.Mock(
            data=[{"user_id": USER, "avatar_url": self.update.call_args.args[0]["avatar_url"]}]
        )
        self.old = f"{BASE}/auth0_u1/old.jpg"
        self.upload = mock.patch.object(storage, "upload_avatar", return_value=f"{BASE}/auth0_u1/new.jpg").start()
        self.delete = mock.patch.object(storage, "delete_avatar").start()
        for p in (
            mock.patch.object(auth, "get_supabase_admin", return_value=self.db),
            mock.patch.object(auth, "_profile_row", side_effect=lambda _: {"avatar_url": self.old}),
            mock.patch.object(auth, "_user_payload", return_value={}),
        ):
            p.start()
        self.addCleanup(mock.patch.stopall)

    def call(self, view, method, data=None):
        with self.app.test_request_context(method=method, data=data, content_type="multipart/form-data"):
            g.user = {"sub": USER}
            g.user_id = USER
            response = view.__wrapped__()
            return response if isinstance(response, tuple) else (response, response.status_code)

    def post(self, content, filename="photo.jpg"):
        return self.call(auth.upload_avatar, "POST", {"file": (io.BytesIO(content), filename)})

    def test_an_upload_replaces_the_old_photo(self):
        response, status = self.post(JPEG)
        self.assertEqual(status, 200)
        self.upload.assert_called_once_with(USER, JPEG, "image/jpeg")
        self.assertEqual(response.get_json()["profile"]["avatar_url"], f"{BASE}/auth0_u1/new.jpg")
        self.delete.assert_called_once_with(USER, self.old)

    def test_the_type_comes_from_the_bytes_not_the_name(self):
        self.post(PNG, filename="photo.jpg")
        self.assertEqual(self.upload.call_args.args[2], "image/png")

    def test_a_non_image_is_refused(self):
        response, status = self.post(b"%PDF-1.7 ...", filename="photo.jpg")
        self.assertEqual(status, 400)
        self.assertIn("error", response.get_json())
        self.upload.assert_not_called()

    def test_a_photo_over_2mb_is_refused(self):
        _, status = self.post(JPEG + b"\x00" * storage.AVATAR_MAX_BYTES)
        self.assertEqual(status, 413)
        self.upload.assert_not_called()

    def test_a_missing_file_is_refused(self):
        _, status = self.call(auth.upload_avatar, "POST", {})
        self.assertEqual(status, 400)

    def test_a_failed_profile_save_removes_the_new_upload(self):
        self.update.return_value.eq.return_value.execute.side_effect = RuntimeError("db down")
        _, status = self.post(JPEG)
        self.assertEqual(status, 502)
        self.delete.assert_called_once_with(USER, f"{BASE}/auth0_u1/new.jpg")

    def test_delete_clears_the_url_and_the_object(self):
        response, status = self.call(auth.delete_avatar, "DELETE")
        self.assertEqual(status, 200)
        self.assertEqual(self.update.call_args.args[0], {"avatar_url": None})
        self.assertIsNone(response.get_json()["profile"]["avatar_url"])
        self.delete.assert_called_once_with(USER, self.old)


if __name__ == "__main__":
    unittest.main()
