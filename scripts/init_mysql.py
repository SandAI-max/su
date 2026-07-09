"""初始化 MySQL 数据库 feishu_Agent：建表 + 插入样本数据"""
from __future__ import annotations

import datetime

import pymysql

DB_CONFIG = {
    "host": "localhost",
    "port": 3306,
    "user": "root",
    "password": "your_mysql_password",
}


def main():
    # 连接（不指定数据库）
    conn = pymysql.connect(**DB_CONFIG)
    cursor = conn.cursor()

    # 创建数据库
    cursor.execute("DROP DATABASE IF EXISTS `feishu_Agent`")
    cursor.execute(
        "CREATE DATABASE `feishu_Agent` DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
    )
    cursor.execute("USE `feishu_Agent`")

    # ==================== 建表 ====================

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS system_metrics (
            id INT AUTO_INCREMENT PRIMARY KEY COMMENT '记录ID',
            collect_time DATETIME NOT NULL COMMENT '采集时间',
            cpu_usage DECIMAL(5,2) NOT NULL COMMENT 'CPU使用率(%)',
            memory_usage DECIMAL(5,2) NOT NULL COMMENT '内存使用率(%)',
            disk_usage DECIMAL(5,2) NOT NULL COMMENT '磁盘使用率(%)',
            disk_io DECIMAL(10,2) NOT NULL COMMENT '磁盘IO(MB/s)',
            network_traffic DECIMAL(10,2) NOT NULL COMMENT '网络吞吐(MB/s)',
            qps INT NOT NULL DEFAULT 0 COMMENT '系统QPS',
            error_rate DECIMAL(5,2) NOT NULL DEFAULT 0 COMMENT '错误率(%)',
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            INDEX idx_collect_time (collect_time)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='系统性能监控指标'
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS alarm_records (
            id INT AUTO_INCREMENT PRIMARY KEY COMMENT '告警ID',
            alarm_time DATETIME NOT NULL COMMENT '告警时间',
            alarm_type VARCHAR(50) NOT NULL COMMENT '告警类型(CPU/MEMORY/DISK/NETWORK/APP)',
            severity VARCHAR(20) NOT NULL DEFAULT 'WARNING' COMMENT '严重级别(INFO/WARNING/CRITICAL)',
            content VARCHAR(500) NOT NULL COMMENT '告警内容',
            source VARCHAR(100) NOT NULL COMMENT '告警来源',
            status TINYINT NOT NULL DEFAULT 1 COMMENT '状态(1-未处理/2-处理中/3-已解决)',
            handler VARCHAR(100) DEFAULT NULL COMMENT '处理人',
            handled_at DATETIME DEFAULT NULL COMMENT '处理时间',
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            INDEX idx_alarm_time (alarm_time),
            INDEX idx_status (status),
            INDEX idx_severity (severity)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='告警记录表'
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS app_deployments (
            id INT AUTO_INCREMENT PRIMARY KEY COMMENT '发布ID',
            app_name VARCHAR(100) NOT NULL COMMENT '应用名称',
            version VARCHAR(50) NOT NULL COMMENT '版本号',
            deploy_time DATETIME NOT NULL COMMENT '发布时间',
            status VARCHAR(20) NOT NULL DEFAULT 'pending' COMMENT '状态(pending/running/success/failed/rollback)',
            operator VARCHAR(100) NOT NULL COMMENT '操作人',
            commit_id VARCHAR(40) DEFAULT NULL COMMENT 'Git提交ID',
            description TEXT COMMENT '发布说明',
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            INDEX idx_app_name (app_name),
            INDEX idx_deploy_time (deploy_time),
            INDEX idx_status (status)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='应用发布记录表'
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS agent_logs (
            id INT AUTO_INCREMENT PRIMARY KEY COMMENT '日志ID',
            session_id VARCHAR(100) NOT NULL COMMENT '会话ID',
            query TEXT NOT NULL COMMENT '用户问题',
            answer TEXT COMMENT 'Agent回答',
            tools_used JSON DEFAULT NULL COMMENT '使用的工具列表',
            execution_time INT DEFAULT NULL COMMENT '执行耗时(ms)',
            token_usage INT DEFAULT NULL COMMENT 'Token消耗',
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            INDEX idx_session_id (session_id),
            INDEX idx_created_at (created_at)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='Agent对话日志'
    """)

    print("所有表创建完成")

    # ==================== 插入样本数据 ====================

    now = datetime.datetime.now()

    # system_metrics - 过去24小时每小时一条
    metrics_data = []
    for i in range(24):
        t = now - datetime.timedelta(hours=i)
        metrics_data.append((
            t,
            40.0 + float((i % 10) * 5),   # cpu
            55.0 + float((i % 8) * 3),    # memory
            45.0 + float((i % 6) * 2),    # disk
            30.0 + float((i % 5) * 10),   # disk_io
            50.0 + float((i % 7) * 5),    # network
            1000 + i * 50,                 # qps
            1.0 + float((i % 4) * 0.5),   # error_rate
        ))
    cursor.executemany(
        "INSERT INTO system_metrics (collect_time, cpu_usage, memory_usage, disk_usage, disk_io, network_traffic, qps, error_rate) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
        metrics_data,
    )
    print(f"插入 {len(metrics_data)} 条 system_metrics")

    # alarm_records
    alarms = [
        (now - datetime.timedelta(hours=2), "CPU", "CRITICAL", "CPU使用率超过90%，持续5分钟", "系统监控", 3, "张三", now - datetime.timedelta(hours=1)),
        (now - datetime.timedelta(hours=5), "MEMORY", "WARNING", "内存使用率超过85%", "系统监控", 2, "李四", None),
        (now - datetime.timedelta(hours=12), "DISK", "WARNING", "磁盘使用率达到92%", "系统监控", 1, None, None),
        (now - datetime.timedelta(days=1), "APP", "CRITICAL", "用户服务响应超时，错误率25%", "APM监控", 3, "张三", now - datetime.timedelta(days=1, hours=-2)),
        (now - datetime.timedelta(days=2), "NETWORK", "INFO", "网络延迟偶发升高至200ms", "网络监控", 3, "王五", now - datetime.timedelta(days=1)),
        (now - datetime.timedelta(days=3), "CPU", "WARNING", "CPU使用率突增至75%", "系统监控", 3, "李四", now - datetime.timedelta(days=2)),
    ]
    cursor.executemany(
        "INSERT INTO alarm_records (alarm_time, alarm_type, severity, content, source, status, handler, handled_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
        alarms,
    )
    print(f"插入 {len(alarms)} 条 alarm_records")

    # app_deployments
    deployments = [
        ("api-gateway", "v2.3.1", now - datetime.timedelta(hours=3), "success", "张三", "a1b2c3d4", "修复网关超时问题，优化路由性能"),
        ("user-service", "v1.8.0", now - datetime.timedelta(hours=8), "success", "李四", "e5f6g7h8", "新增用户权限管理模块"),
        ("data-service", "v3.1.0", now - datetime.timedelta(hours=24), "failed", "张三", "i9j0k1l2", "升级数据分析引擎，失败后回滚"),
        ("data-service", "v3.0.9", now - datetime.timedelta(hours=23), "success", "张三", "m3n4o5p6", "回滚至稳定版本"),
        ("notification-service", "v1.2.0", now - datetime.timedelta(days=3), "success", "王五", "q7r8s9t0", "集成飞书消息推送通道"),
        ("api-gateway", "v2.3.0", now - datetime.timedelta(days=7), "success", "李四", "u1v2w3x4", "支持金丝雀发布策略"),
    ]
    cursor.executemany(
        "INSERT INTO app_deployments (app_name, version, deploy_time, status, operator, commit_id, description) VALUES (%s, %s, %s, %s, %s, %s, %s)",
        deployments,
    )
    print(f"插入 {len(deployments)} 条 app_deployments")

    conn.commit()
    cursor.close()
    conn.close()
    print("数据库初始化完成!")


if __name__ == "__main__":
    main()
