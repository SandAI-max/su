-- 初始化数据库表结构
CREATE TABLE IF NOT EXISTS system_metrics (
    id INT AUTO_INCREMENT PRIMARY KEY,
    collect_time DATETIME NOT NULL,
    cpu_usage DECIMAL(5,2),
    memory_usage DECIMAL(5,2),
    disk_usage DECIMAL(5,2),
    disk_io DECIMAL(10,2),
    network_traffic DECIMAL(10,2),
    qps INT,
    error_rate DECIMAL(5,2),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS alarm_records (
    id INT AUTO_INCREMENT PRIMARY KEY,
    alarm_time DATETIME NOT NULL,
    alarm_type VARCHAR(50),
    severity VARCHAR(20),
    content VARCHAR(500),
    source VARCHAR(100),
    status TINYINT DEFAULT 1,
    handler VARCHAR(100),
    handled_at DATETIME,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS app_deployments (
    id INT AUTO_INCREMENT PRIMARY KEY,
    app_name VARCHAR(100),
    version VARCHAR(50),
    deploy_time DATETIME,
    status VARCHAR(20),
    operator VARCHAR(100),
    commit_id VARCHAR(40),
    description TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS agent_logs (
    id INT AUTO_INCREMENT PRIMARY KEY,
    session_id VARCHAR(100),
    query TEXT,
    answer TEXT,
    tools_used JSON,
    execution_time INT,
    token_usage INT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS session_meta (
    session_id VARCHAR(100) PRIMARY KEY,
    pinned TINYINT DEFAULT 0,
    custom_title VARCHAR(255),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
);
