import os
from pathlib import Path
import time
from urllib.parse import quote
import boto3
from botocore.client import Config
from botocore.exceptions import ClientError
from db import to_shamsi

MEDIA_OBJECT_CACHE_CONTROL = "public, max-age=31536000, immutable"


def _normalize_public_base_url(raw: str) -> str:
    value = str(raw or "").strip().rstrip("/")
    if not value:
        return ""
    if not value.lower().startswith(("http://", "https://")):
        value = f"https://{value}"
    return value.rstrip("/")


class ArvanS3Storage:
    """ArvanCloud Object Storage manager for private backups and public exercise media."""

    def __init__(self):
        self.endpoint = os.environ.get("S3_ENDPOINT", "https://s3.ir-central1.arvanstorage.ir").strip()
        self.bucket = os.environ.get("S3_BUCKET", "nemov-storage").strip() or "nemov-storage"
        self.backup_bucket = os.environ.get("S3_BACKUP_BUCKET", "").strip() or self.bucket
        self.access_key = os.environ.get("S3_ACCESS_KEY", "").strip()
        self.secret_key = os.environ.get("S3_SECRET_KEY", "").strip()
        self.local_fallback_dir = os.environ.get("S3_LOCAL_FALLBACK_DIR", "").strip()
        self.public_base_url = _normalize_public_base_url(os.environ.get("S3_PUBLIC_BASE_URL", ""))
        self._client = None
        self._media_cache = None
        self._media_cache_time = 0.0

    @property
    def client(self):
        if self._client is None and self.access_key and self.secret_key:
            self._client = boto3.client(
                "s3",
                endpoint_url=self.endpoint,
                aws_access_key_id=self.access_key,
                aws_secret_access_key=self.secret_key,
                config=Config(s3={"addressing_style": "virtual"}, signature_version="s3v4"),
            )
        return self._client

    def is_configured(self) -> bool:
        return bool(self.access_key and self.secret_key and self.bucket)

    def is_backup_bucket_separated(self) -> bool:
        """Returns True when backups target a dedicated bucket distinct from public media."""
        return bool(self.backup_bucket and self.backup_bucket != self.bucket)

    def _backup_read_buckets(self) -> list[str]:
        """Orders private backup bucket first, then legacy media bucket for backward compatibility."""
        if self.backup_bucket and self.backup_bucket != self.bucket:
            return [self.backup_bucket, self.bucket]
        return [self.bucket]

    def _local_fallback_path(self, key: str) -> Path | None:
        if not self.local_fallback_dir:
            return None
        base = Path(self.local_fallback_dir).resolve()
        rel = key.lstrip("/").replace("\\", "/")
        if ".." in rel.split("/"):
            raise ValueError("Invalid storage key")
        return base / rel

    def backup_exists(self, phone: str) -> bool:
        key = f"backups/{phone}/nemov.db"
        if not self.client:
            if self.local_fallback_dir:
                p = self._local_fallback_path(key)
                return bool(p and p.exists())
            return False
        for bucket_name in self._backup_read_buckets():
            try:
                self.client.head_object(Bucket=bucket_name, Key=key)
                return True
            except ClientError:
                continue
        return False

    def get_public_media_url(self, filename: str, is_image: bool = False) -> str:
        folder = "image" if is_image else "video"
        if self.public_base_url:
            return f"{self.public_base_url}/{folder}/{quote(filename)}"
        host = self.endpoint.replace("https://", "").replace("http://", "").rstrip("/")
        return f"https://{self.bucket}.{host}/{folder}/{quote(filename)}"

    def upload_backup(self, phone: str, file_bytes: bytes):
        key = f"backups/{phone}/nemov.db"
        if not self.client:
            if self.local_fallback_dir:
                p = self._local_fallback_path(key)
                if p is not None:
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_bytes(file_bytes)
                return
            raise RuntimeError("S3 storage credentials are not configured.")
        self.client.put_object(
            Bucket=self.backup_bucket,
            Key=key,
            Body=file_bytes,
            ContentType="application/octet-stream",
            ACL="private",
        )

    def download_backup(self, phone: str) -> bytes | None:
        key = f"backups/{phone}/nemov.db"
        if not self.client:
            if self.local_fallback_dir:
                p = self._local_fallback_path(key)
                if p and p.exists():
                    return p.read_bytes()
            return None
        for bucket_name in self._backup_read_buckets():
            try:
                resp = self.client.get_object(Bucket=bucket_name, Key=key)
                return resp["Body"].read()
            except ClientError:
                continue
        return None

    def generate_presigned_download_url(self, phone: str, expires_in: int = 900) -> str | None:
        """Generates a short-lived presigned GET URL for a coach's private backup file."""
        key = f"backups/{phone}/nemov.db"
        if not self.client:
            return None
        for bucket_name in self._backup_read_buckets():
            try:
                self.client.head_object(Bucket=bucket_name, Key=key)
            except ClientError:
                continue
            try:
                return self.client.generate_presigned_url(
                    "get_object",
                    Params={"Bucket": bucket_name, "Key": key},
                    ExpiresIn=int(expires_in),
                    HttpMethod="GET",
                )
            except Exception:
                continue
        return None

    def delete_backup(self, phone: str):
        keys = (
            f"backups/{phone}/nemov.db",
            f"backups/{phone}/metadata.json",
        )
        if not self.client:
            if self.local_fallback_dir:
                for key in keys:
                    p = self._local_fallback_path(key)
                    if p and p.exists():
                        try:
                            p.unlink()
                        except Exception:
                            pass
            return
        for bucket_name in self._backup_read_buckets():
            for key in keys:
                try:
                    self.client.delete_object(Bucket=bucket_name, Key=key)
                except Exception:
                    pass

    def upload_backup_snapshot(self, phone: str, revision: int, file_bytes: bytes) -> str:
        """Uploads a versioned Gold snapshot (`backups/<phone>/history/rev_<N>.db`)."""
        key = f"backups/{phone}/history/rev_{int(revision)}.db"
        if not self.client:
            if self.local_fallback_dir:
                p = self._local_fallback_path(key)
                if p is not None:
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_bytes(file_bytes)
                return key
            raise RuntimeError("S3 storage credentials are not configured.")
        self.client.put_object(
            Bucket=self.backup_bucket,
            Key=key,
            Body=file_bytes,
            ContentType="application/octet-stream",
            ACL="private",
        )
        return key

    def download_backup_snapshot(self, s3_key: str) -> bytes | None:
        if not self.client:
            if self.local_fallback_dir:
                p = self._local_fallback_path(s3_key)
                if p and p.exists():
                    return p.read_bytes()
            return None
        for bucket_name in self._backup_read_buckets():
            try:
                resp = self.client.get_object(Bucket=bucket_name, Key=s3_key)
                return resp["Body"].read()
            except ClientError:
                continue
        return None

    def delete_object_key(self, s3_key: str) -> None:
        if not s3_key:
            return
        if not self.client:
            if self.local_fallback_dir:
                p = self._local_fallback_path(s3_key)
                if p and p.exists():
                    try:
                        p.unlink()
                    except Exception:
                        pass
            return
        buckets = (
            self._backup_read_buckets()
            if s3_key.lstrip("/").startswith("backups/")
            else [self.bucket]
        )
        for bucket_name in buckets:
            try:
                self.client.delete_object(Bucket=bucket_name, Key=s3_key)
            except Exception:
                pass

    def generate_presigned_upload_url(
        self,
        filename: str,
        content_type: str,
        is_image: bool = False,
        expires_in: int = 900,
    ) -> dict:
        """Generates a short-lived presigned PUT URL so desktop clients upload directly to Arvan S3."""
        if not self.client:
            raise RuntimeError("S3 storage credentials are not configured.")
        folder = "image" if is_image else "video"
        key = f"{folder}/{filename}"
        upload_url = self.client.generate_presigned_url(
            "put_object",
            Params={
                "Bucket": self.bucket,
                "Key": key,
                "ContentType": content_type,
                "ACL": "public-read",
                "CacheControl": MEDIA_OBJECT_CACHE_CONTROL,
            },
            ExpiresIn=expires_in,
            HttpMethod="PUT",
        )
        self._media_cache = None
        return {
            "upload_url": upload_url,
            "headers": {
                "Content-Type": content_type,
                "x-amz-acl": "public-read",
                "Cache-Control": MEDIA_OBJECT_CACHE_CONTROL,
            },
            "key": key,
            "expires_in": expires_in,
        }

    def upload_media(self, filename: str, file_bytes: bytes, content_type: str, is_image: bool = False):
        if not self.client:
            raise RuntimeError("S3 storage credentials are not configured.")
        folder = "image" if is_image else "video"
        self.client.put_object(
            Bucket=self.bucket,
            Key=f"{folder}/{filename}",
            Body=file_bytes,
            ContentType=content_type,
            ACL="public-read",
            CacheControl=MEDIA_OBJECT_CACHE_CONTROL,
        )
        self._media_cache = None

    def copy_media(
        self,
        src_filename: str,
        dst_filename: str,
        is_image: bool = False,
        content_type: str | None = None,
        delete_source: bool = False,
    ) -> dict:
        if not self.client:
            raise RuntimeError("S3 storage credentials are not configured.")
        folder = "image" if is_image else "video"
        src_key = f"{folder}/{src_filename}"
        dst_key = f"{folder}/{dst_filename}"
        try:
            meta = self.client.head_object(Bucket=self.bucket, Key=src_key)
        except ClientError as exc:
            raise FileNotFoundError(src_key) from exc
        size_bytes = int(meta.get("ContentLength", 0))
        resolved_ctype = (
            (content_type or "").strip()
            or meta.get("ContentType")
            or ("image/jpeg" if is_image else "video/mp4")
        )
        self.client.copy_object(
            Bucket=self.bucket,
            CopySource={"Bucket": self.bucket, "Key": src_key},
            Key=dst_key,
            ContentType=resolved_ctype,
            CacheControl=MEDIA_OBJECT_CACHE_CONTROL,
            ACL="public-read",
            MetadataDirective="REPLACE",
        )
        should_delete = bool(delete_source and src_key != dst_key)
        if should_delete:
            self.client.delete_object(Bucket=self.bucket, Key=src_key)
        self._media_cache = None
        return {
            "src_key": src_key,
            "dst_key": dst_key,
            "content_type": resolved_ctype,
            "size": size_bytes,
            "deleted_source": should_delete,
        }

    def delete_media(self, filename: str, is_image: bool | None = None):
        if not self.client:
            return
        keys = []
        if is_image is True:
            keys = [f"image/{filename}", f"images/{filename}"]
        elif is_image is False:
            keys = [f"video/{filename}", f"videos/{filename}"]
        else:
            keys = [f"video/{filename}", f"image/{filename}"]
        for k in keys:
            try:
                self.client.delete_object(Bucket=self.bucket, Key=k)
            except Exception:
                pass
        self._media_cache = None

    def head_media(self, filename: str, is_image: bool = False) -> dict | None:
        if not self.client:
            return None
        folder = "image" if is_image else "video"
        try:
            res = self.client.head_object(Bucket=self.bucket, Key=f"{folder}/{filename}")
            return {
                "size": res.get("ContentLength", 0),
                "content_type": res.get("ContentType", "image/jpeg" if is_image else "video/mp4"),
            }
        except ClientError:
            return None

    def list_media(self, origin_url: str = "", cache_ttl: int = 600, force_refresh: bool = False):
        now = time.time()
        if not force_refresh and self._media_cache is not None and (now - self._media_cache_time) < cache_ttl:
            return self._media_cache

        items = []
        total_mb = 0.0
        if not self.client:
            return items, "0.00"

        paginator = self.client.get_paginator("list_objects_v2")
        for prefix, mtype in (("video/", "video"), ("image/", "image")):
            try:
                for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix):
                    for obj in page.get("Contents", []):
                        key = obj["Key"]
                        fn = key.replace(prefix, "", 1)
                        if not fn:
                            continue
                        sz_mb = round(obj["Size"] / (1024 * 1024), 2)
                        total_mb += sz_mb
                        lm = obj.get("LastModified")
                        iso = lm.isoformat() if lm else ""
                        shamsi = to_shamsi(lm) if lm else "-"
                        items.append({
                            "filename": fn,
                            "type": mtype,
                            "file_size_mb": sz_mb,
                            "upload_date": iso,
                            "upload_shamsi": shamsi,
                            "url": f"{origin_url}/{mtype}/{quote(fn)}" if origin_url else f"/{mtype}/{quote(fn)}",
                        })
            except Exception:
                pass

        items.sort(key=lambda x: x.get("upload_date", ""), reverse=True)
        res = (items, f"{total_mb:.2f}")
        self._media_cache = res
        self._media_cache_time = now
        return res
