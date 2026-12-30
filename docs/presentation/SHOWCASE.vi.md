<p align="center"><img src="images/banner-vi.png" alt="Chuyển MySQL, PostgreSQL sang MariaDB"></p>

# Showcase: Chuyển MySQL, PostgreSQL sang MariaDB

[English](SHOWCASE.md) · **Tiếng Việt** · [Về README](../../README.vi.md)

Kiểm tra schema MySQL, chuyển DDL PostgreSQL và in runbook chuyển sang MariaDB.

Tải về: [PowerPoint](vdb-mariadb-migrate-vi.pptx) · [PDF](vdb-mariadb-migrate-vi.pdf)

## Tìm ra lỗi trước đêm chuyển dữ liệu

| Trước đây | Với dự án này |
| --- | --- |
| Đang nạp thì dừng vì gặp collation lạ | check-mysql liệt kê collation của MySQL 8 và collation MariaDB thay thế |
| Viết lại bảng PostgreSQL bằng tay | pg-ddl chuyển bảng, khoá, sequence, enum và index đơn giản |
| Các bước chuyển hệ thống chỉ một người nhớ | plan in lệnh dump, nạp, chuyển đổi, rollback và checklist |

## Ba lệnh

<img src="images/features-vi.png" alt="Kiểm tra MySQL; Collation tiếng Việt; DDL PostgreSQL; Runbook di chuyển; Tệp dump hoặc máy chủ; Dùng được trong CI">

## Một lần di chuyển diễn ra thế nào

<img src="images/flow-vi.png" alt="Xuất schema → Kiểm tra hoặc chuyển → Sửa schema → Lập kế hoạch → Di chuyển">

## Bên trong công cụ

| Thành phần | Nhiệm vụ |
| --- | --- |
| mysql_check.py, live.py | Quy tắc MySQL cho tệp dump và máy chủ đang chạy |
| pg_ddl.py, pg_types.py | Bộ đọc PostgreSQL và bảng ánh xạ kiểu |
| plan.py | Sinh runbook |
| report.py | Xuất dạng văn bản và JSON |
| tests/ | Unit test và integration test trên container thật |

## Kiểm tra schema ngay

1. Chỉ xuất cấu trúc, không xuất dữ liệu
2. Chạy check-mysql hoặc pg-ddl và đọc từng dòng ERROR
3. Chạy plan với dung lượng và thời gian dừng cho phép

```bash
pipx install \
  git+https://github.com/hitechcloudvn/vdb-mariadb-migrate

# MySQL: find incompatible schema items
vdb-migrate check-mysql --ddl schema.sql

# PostgreSQL: translate the schema
vdb-migrate pg-ddl schema.pg.sql --target 11.4 -o out.sql

# print a runbook for your size and downtime
vdb-migrate plan --source mysql --size-gb 120 \
  --downtime-min 30 --target 11.4 --schemas shop
```

## Phần bạn vẫn phải tự làm

- **Không chuyển dữ liệu.** Công cụ chỉ kiểm tra, chuyển cú pháp và lập kế hoạch. Dump và nạp do bạn chạy
- **Chỉ hỗ trợ một phần PostgreSQL.** Hàm, trigger, view, policy và index GIN/GiST được báo cáo rồi bỏ qua
- **Vector cần 11.8.** Cột pgvector chỉ chuyển sang VECTOR khi dùng --target 11.8

## Xem trước bài giới thiệu

[<img src="images/deck-vi.png" alt="Xem trước bài giới thiệu">](vdb-mariadb-migrate-vi.pdf)
