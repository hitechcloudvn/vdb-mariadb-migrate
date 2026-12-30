<p align="center"><img src="docs/presentation/images/banner-vi.png" alt="Chuyển MySQL, PostgreSQL sang MariaDB: Kiểm tra schema MySQL, chuyển DDL PostgreSQL và in runbook chuyển sang MariaDB"></p>

# Chuyển MySQL, PostgreSQL sang MariaDB

[English](README.md) · **Tiếng Việt**

Công cụ dòng lệnh cho lập trình viên và người quản trị chuẩn bị chuyển database sang MariaDB, nhất là HiTechCloud vDB MariaDB (11.8, 11.4 hoặc 10.11 LTS). `vdb-migrate` đọc schema, liệt kê chỗ không chạy được kèm cách sửa, và in các bước di chuyển. Công cụ không chép dữ liệu: bạn tự chạy dump và nạp. Cần Python 3.10 trở lên.

> Dự án độc lập của HiTechCloud. Không phải sản phẩm chính thức của, và không được MariaDB Foundation hay MariaDB plc bảo trợ. MariaDB là nhãn hiệu của MariaDB plc / MariaDB Foundation.

**Showcase**: [tính năng, luồng xử lý, thành phần](docs/presentation/SHOWCASE.vi.md) · **Bài giới thiệu**: [PowerPoint](docs/presentation/vdb-mariadb-migrate-vi.pptx), [PDF](docs/presentation/vdb-mariadb-migrate-vi.pdf)

<p align="center"><img src="docs/presentation/images/features-vi.png" alt="Ba lệnh: Kiểm tra MySQL; Collation tiếng Việt; DDL PostgreSQL; Runbook di chuyển; Tệp dump hoặc máy chủ; Dùng được trong CI"></p>

## Cách hoạt động

<p align="center"><img src="docs/presentation/images/flow-vi.png" alt="Xuất schema → Kiểm tra hoặc chuyển → Sửa schema → Lập kế hoạch → Di chuyển"></p>

## Các lệnh

| Lệnh | Chức năng |
|---|---|
| `check-mysql` | Quét schema MySQL (file dump hoặc máy chủ đang chạy) tìm điểm không tương thích với MariaDB |
| `pg-ddl` | Chuyển DDL PostgreSQL (`pg_dump --schema-only`) sang DDL MariaDB, kèm cảnh báo |
| `plan` | In runbook di chuyển từng bước (tuỳ chọn dump, chuyển đổi, rollback, checklist) |

## Cài đặt

```sh
pipx install git+https://github.com/hitechcloudvn/vdb-mariadb-migrate
# hoặc tải wheel trong trang GitHub Releases: pip install vdb_mariadb_migrate-0.1.0-py3-none-any.whl
```

## Bắt đầu nhanh

### MySQL → MariaDB

```sh
# từ file dump
mysqldump --no-data --routines --triggers --events --set-gtid-purged=OFF -h <source-host> -u <user> -p --databases shop > schema.sql
vdb-migrate check-mysql --ddl schema.sql

# hoặc trực tiếp từ máy chủ (thông tin đăng nhập qua biến môi trường, không qua tham số)
export MYSQL_HOST=<source-host> MYSQL_USER=<user> MYSQL_SSL_CA=ca.pem
read -rs MYSQL_PASSWORD && export MYSQL_PASSWORD
vdb-migrate check-mysql --live --schema shop
```

Ví dụ kết quả:

```text
ERROR   collation-0900         customers: Collation utf8mb4_vi_0900_ai_ci does not exist in MariaDB
        -> Use utf8mb4_uca1400_vietnamese_ai_ci
ERROR   functional-index       customers.idx_email_lower: Functional key parts ((expr)) are MySQL 8 syntax; MariaDB does not support them
        -> Add a generated column for the expression and index that column
WARNING sql-mode               @@sql_mode: Source uses ONLY_FULL_GROUP_BY, NO_ZERO_IN_DATE, NO_ZERO_DATE; MariaDB does not enable them by default
```

Mã thoát là `1` khi có lỗi (tiện dùng trong CI). Dùng `--format json` cho công cụ khác.

Các điểm được kiểm tra:

* collation `utf8mb4_0900_*` → gợi ý collation `utf8mb4_uca1400_*` tương đương (có tiếng Việt)
* cột `JSON` (trong MariaDB là bí danh của LONGTEXT) và toán tử `->` / `->>` (MariaDB không có)
* tài khoản `caching_sha2_password` / `sha256_password` (live: `mysql.user`; file: `CREATE USER`)
* cột sinh (generated) có `NOT NULL`, thuộc tính `SRID`, cột và index ẩn (invisible)
* index hàm `((expr))`, khác biệt của `JSON_TABLE`, Group Replication
* từ khoá dành riêng của MariaDB dùng làm tên, engine không phải InnoDB, `ENCRYPTION='Y'`
* `sql_mode` (`ONLY_FULL_GROUP_BY`, `NO_ZERO_DATE`, ... là mặc định của MySQL 8)

### PostgreSQL → MariaDB

```sh
pg_dump --schema-only --no-owner --no-privileges -h <source-host> -U <user> -d app -f schema.pg.sql
vdb-migrate pg-ddl schema.pg.sql --target 11.4 -o schema.mariadb.sql
```

Phạm vi hỗ trợ: `CREATE TABLE` (cột, giá trị mặc định, `NOT NULL`, ràng buộc trên cột và
trên bảng), `ALTER TABLE ... ADD CONSTRAINT` (PK/UNIQUE/FK/CHECK), sequence của cột
`serial`/`nextval`/identity → `AUTO_INCREMENT`, `CREATE [UNIQUE] INDEX`,
`CREATE TYPE ... AS ENUM` → `ENUM(...)`, pgvector `vector(n)` + index HNSW/IVFFlat →
`VECTOR(n)` + `VECTOR INDEX` (với `--target 11.8`).

| PostgreSQL | MariaDB |
|---|---|
| `serial` / `bigserial` / identity | `INT` / `BIGINT ... AUTO_INCREMENT` |
| `text`, `varchar` (không độ dài) | `LONGTEXT` (`VARCHAR(768)` khi nằm trong khoá) |
| `jsonb`, `json` | `JSON` |
| `uuid` | `UUID` (kiểu gốc, MariaDB 10.7+) |
| `boolean` | `BOOLEAN` |
| `timestamptz` / `timestamp` | `DATETIME(6)` (lưu theo UTC) |
| `bytea` | `LONGBLOB` |
| `inet` | `INET6` |
| mảng (`text[]`) | `JSON` (có báo cáo) |
| `vector(n)` (pgvector) | `VECTOR(n)` trên 11.8; báo lỗi trên 10.11/11.4 |

Function, trigger, view, policy, index GIN/GiST, index biểu thức và index UNIQUE một phần
được báo cáo và bỏ qua, bạn cần chuyển thủ công. Cảnh báo in ra stderr; với `--strict` lệnh
trả mã `1` khi có lỗi.

### Runbook

```sh
vdb-migrate plan --source mysql --size-gb 120 --downtime-min 30 --target 11.4 --schemas shop
```

In ra Markdown: nên chọn tuỳ chọn đặt hàng vDB nào, các bước kiểm tra tương thích, schema
và dữ liệu (`mysqldump --single-transaction --source-data=2`, hoặc xuất CSV với
PostgreSQL), cách chuyển đổi (dump rồi nạp, hoặc đồng bộ bằng replication khi thời gian
dừng cho phép ngắn hơn thời gian nạp: hãy hỏi bộ phận hỗ trợ xem dịch vụ của bạn có cấu
hình được replication chiều vào hay không), kiểm chứng, rollback và checklist.

## Lưu ý về vDB MariaDB

* Đặt mua và lấy thông tin kết nối trong cổng khách hàng https://my.hitechcloud.vn; giá
  xem trên [trang sản phẩm](https://hitechcloud.vn/vdb-mariadb/).
* vDB MariaDB cung cấp 11.8 LTS, 11.4 LTS và 10.11 LTS; MariaDB Vector cần 11.8. Bản 11.8
  LTS đã chọn được trong form đặt hàng và API.
* Luôn kết nối bằng TLS với chứng chỉ CA lấy từ cổng khách hàng.

## Phát triển

[![CI](https://github.com/hitechcloudvn/vdb-mariadb-migrate/actions/workflows/ci.yml/badge.svg)](https://github.com/hitechcloudvn/vdb-mariadb-migrate/actions/workflows/ci.yml)

```sh
pip install -e '.[dev]'
ruff check . && ruff format --check . && mypy && pytest
```

CI còn chạy kiểm thử tích hợp: DDL chuyển từ PostgreSQL được áp dụng lên container
MariaDB **10.11, 11.4 và 11.8** (FK, CHECK, UNIQUE, giá trị mặc định, tìm kiếm vector trên
11.8) và `check-mysql --live` quét một container **MySQL 8.0** thật.

## Giấy phép

Apache-2.0, xem [LICENSE](LICENSE).

## Tài liệu dự án

[Giấy phép](LICENSE) · [Thông báo pháp lý](NOTICE) · [Chính sách bảo mật](SECURITY.md) · [Đóng góp](CONTRIBUTING.md) · [Quy tắc ứng xử](CODE_OF_CONDUCT.md) · [Hỗ trợ](SUPPORT.md) · [Nhật ký thay đổi](CHANGELOG.md)
