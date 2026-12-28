-- MySQL 8.0 schema (mysqldump --no-data style) with typical MariaDB migration issues.
/*!40101 SET NAMES utf8mb4 */;
CREATE TABLE `customers` (
  `id` bigint NOT NULL AUTO_INCREMENT,
  `email` varchar(255) COLLATE utf8mb4_0900_ai_ci NOT NULL,
  `name_vi` varchar(200) COLLATE utf8mb4_vi_0900_ai_ci DEFAULT NULL,
  `profile` json DEFAULT NULL,
  `email_domain` varchar(255) GENERATED ALWAYS AS (substring_index(`email`,'@',-1)) VIRTUAL NOT NULL,
  `location` point NOT NULL /*!80003 SRID 4326 */,
  `secret_note` text /*!80023 INVISIBLE */,
  `general` int DEFAULT NULL,
  PRIMARY KEY (`id`),
  KEY `idx_email_lower` ((lower(`email`))),
  KEY `idx_name` (`name_vi`) /*!80000 INVISIBLE */
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE `orders` (
  `id` bigint NOT NULL AUTO_INCREMENT,
  `customer_id` bigint NOT NULL,
  `total` decimal(12,2) NOT NULL,
  PRIMARY KEY (`id`),
  KEY `customer_id` (`customer_id`),
  CONSTRAINT `orders_ibfk_1` FOREIGN KEY (`customer_id`) REFERENCES `customers` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE VIEW `v_customer_city` AS SELECT `id`, `profile`->>'$.city' AS `city` FROM `customers`;

CREATE USER IF NOT EXISTS 'legacy_app'@'localhost' IDENTIFIED WITH caching_sha2_password;
