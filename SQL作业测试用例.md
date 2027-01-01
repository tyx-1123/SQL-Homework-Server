# SQL 作业测试用例｜MySQL 8

本文供教师测试判研平台使用。发布作业时，只把对应的「教师题目」复制到「题目要求」栏。标准 SQL、隐藏数据和学生示例答案分别放在下文，便于分开复制。

| 作业 | 考查内容 | 教师配置 | 学生提交 |
| --- | --- | --- | --- |
| 01 及格名单 | 建表、插入、筛选、排序 | 完整标准 SQL，隐藏测试留空 | 完整脚本 |
| 02 各班最高分 | 分组、关联、并列、空值 | 标准查询和 3 组隐藏测试 | 一条 SELECT |

两题均保留行顺序，**不要勾选「忽略行顺序」**。参考图、手填预期结果和编辑器初始脚本均可留空。以下结果为预期值，未实际执行。

## 作业 01　生成数据库课程及格名单

### 教师题目

请使用 MySQL 8 编写一份可在空数据库中独立执行的完整 SQL 脚本。

1. 创建成绩表 `lab01_scores`，包含学号 `student_id INT`、姓名 `student_name VARCHAR(30)` 和成绩 `score INT`。学号为主键，姓名不能为空，成绩允许为 NULL。
2. 将下表中的 6 条记录插入成绩表。NULL 表示缺考。
3. 查询成绩大于或等于 60 分的学生，依次返回 `student_id`、`student_name`、`score` 三列。
4. 按成绩从高到低排序。成绩相同时，学号小的排在前面。最后一条语句必须是返回名单的查询。

| student_id | student_name | score |
| ---: | --- | ---: |
| 1001 | 林晓 | 86 |
| 1002 | 陈宇 | 59 |
| 1003 | 李悦 | 60 |
| 1004 | 王晨 | 95 |
| 1005 | 周宁 | 86 |
| 1006 | 赵安 | NULL |

### 教师标准 SQL

```sql
CREATE TABLE lab01_scores (
    student_id INT PRIMARY KEY,
    student_name VARCHAR(30) NOT NULL,
    score INT NULL
);

INSERT INTO lab01_scores (student_id, student_name, score) VALUES
    (1001, '林晓', 86),
    (1002, '陈宇', 59),
    (1003, '李悦', 60),
    (1004, '王晨', 95),
    (1005, '周宁', 86),
    (1006, '赵安', NULL);

SELECT student_id, student_name, score
FROM lab01_scores
WHERE score >= 60
ORDER BY score DESC, student_id ASC;
```

### 学生 SQL 答案 A　正确示例

```sql
CREATE TABLE lab01_scores (
    student_id INT,
    student_name VARCHAR(30) NOT NULL,
    score INT,
    PRIMARY KEY (student_id)
);

INSERT INTO lab01_scores VALUES
    (1001, '林晓', 86),
    (1002, '陈宇', 59),
    (1003, '李悦', 60),
    (1004, '王晨', 95),
    (1005, '周宁', 86),
    (1006, '赵安', NULL);

SELECT s.student_id, s.student_name, s.score
FROM lab01_scores AS s
WHERE s.score >= 60
ORDER BY s.score DESC, s.student_id;
```

**预期结果**应包含 4 人。李悦恰好 60 分，须保留。林晓和周宁同分，林晓排在前面。

| student_id | student_name | score |
| ---: | --- | ---: |
| 1004 | 王晨 | 95 |
| 1001 | 林晓 | 86 |
| 1005 | 周宁 | 86 |
| 1003 | 李悦 | 60 |

### 学生 SQL 答案 B　漏掉及格线上的学生

```sql
CREATE TABLE lab01_scores (
    student_id INT PRIMARY KEY,
    student_name VARCHAR(30) NOT NULL,
    score INT
);

INSERT INTO lab01_scores VALUES
    (1001, '林晓', 86),
    (1002, '陈宇', 59),
    (1003, '李悦', 60),
    (1004, '王晨', 95),
    (1005, '周宁', 86),
    (1006, '赵安', NULL);

SELECT student_id, student_name, score
FROM lab01_scores
WHERE score > 60
ORDER BY score DESC, student_id ASC;
```

**预期判研**为低于 60 分、待复核。查询仅返回 3 人，漏掉了成绩恰好为 60 分的李悦。如果题目核对阶段已经识别出错误，后续执行和结果比对可能跳过。

> 测试 A、B 时分别提交完整脚本。正式判研每次使用独立空库。编辑器的「运行」会保留个人库中的表和数据，同一账号已运行过建表和插入语句后，可选中最后的 SELECT 单独试跑。

## 作业 02　查询各班最高分学生，保留并列

### 教师题目

数据库中已有成绩表 `lab02_scores`，每名学生只有一条成绩记录。

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| student_id | INT | 学号，主键 |
| class_id | INT | 班级编号，非空 |
| student_name | VARCHAR(30) | 姓名，非空 |
| score | INT | 成绩，NULL 表示缺考 |

请只提交一条 SELECT 查询，找出每个班级中成绩最高的学生。

1. 若同班多人并列最高分，须全部返回。
2. 缺考学生不参与排名。全班缺考时，该班不返回任何记录。0 分是有效成绩。
3. 依次返回 `class_id`、`student_id`、`student_name`、`score` 四列。
4. 按班级编号升序排列，同班按学号升序排列。不得写死班级、学号或分数。

### 教师标准 SQL

将下面的查询填入「教师标准 SQL」。在「评分设置」中添加 3 组隐藏测试，每组分别粘贴一个初始化脚本，然后运行预览并保存。

```sql
SELECT s.class_id, s.student_id, s.student_name, s.score
FROM lab02_scores AS s
JOIN (
    SELECT class_id, MAX(score) AS top_score
    FROM lab02_scores
    GROUP BY class_id
) AS t
    ON s.class_id = t.class_id
   AND s.score = t.top_score
ORDER BY s.class_id, s.student_id;
```

### 隐藏测试 1　每班只有一名最高分学生

```sql
CREATE TABLE lab02_scores (
    student_id INT PRIMARY KEY,
    class_id INT NOT NULL,
    student_name VARCHAR(30) NOT NULL,
    score INT
);

INSERT INTO lab02_scores VALUES
    (101, 1, '林晓', 86),
    (102, 1, '陈宇', 92),
    (201, 2, '李悦', 88),
    (202, 2, '王晨', 76);
```

| class_id | student_id | student_name | score |
| ---: | ---: | --- | ---: |
| 1 | 102 | 陈宇 | 92 |
| 2 | 201 | 李悦 | 88 |

### 隐藏测试 2　并列最高分和缺考

```sql
CREATE TABLE lab02_scores (
    student_id INT PRIMARY KEY,
    class_id INT NOT NULL,
    student_name VARCHAR(30) NOT NULL,
    score INT
);

INSERT INTO lab02_scores VALUES
    (303, 3, '周宁', 95),
    (301, 3, '赵安', 95),
    (302, 3, '许乐', 81),
    (401, 4, '苏雨', NULL),
    (402, 4, '何川', 72);
```

| class_id | student_id | student_name | score |
| ---: | ---: | --- | ---: |
| 3 | 301 | 赵安 | 95 |
| 3 | 303 | 周宁 | 95 |
| 4 | 402 | 何川 | 72 |

### 隐藏测试 3　全班缺考与有效零分

```sql
CREATE TABLE lab02_scores (
    student_id INT PRIMARY KEY,
    class_id INT NOT NULL,
    student_name VARCHAR(30) NOT NULL,
    score INT
);

INSERT INTO lab02_scores VALUES
    (501, 5, '叶青', NULL),
    (502, 5, '任远', NULL),
    (601, 6, '宋明', 0),
    (602, 6, '方晴', NULL);
```

| class_id | student_id | student_name | score |
| ---: | ---: | --- | ---: |
| 6 | 601 | 宋明 | 0 |

### 学生 SQL 答案 A　正确示例

```sql
SELECT s.class_id, s.student_id, s.student_name, s.score
FROM lab02_scores AS s
WHERE s.score = (
    SELECT MAX(t.score)
    FROM lab02_scores AS t
    WHERE t.class_id = s.class_id
)
ORDER BY s.class_id ASC, s.student_id ASC;
```

**预期结果**为 3 组全部通过。学生使用相关子查询，教师使用分组连接，两种写法应得到相同结果。

### 学生 SQL 答案 B　每班只取一人

```sql
SELECT class_id, student_id, student_name, score
FROM (
    SELECT class_id, student_id, student_name, score,
           ROW_NUMBER() OVER (
               PARTITION BY class_id
               ORDER BY score DESC, student_id ASC
           ) AS position_no
    FROM lab02_scores
    WHERE score IS NOT NULL
) AS ranked
WHERE position_no = 1
ORDER BY class_id, student_id;
```

**预期判研**为低于 60 分、待复核。若进入执行阶段，预计通过第 1、3 组。第 2 组中，学号 303 的周宁与赵安并列最高分，但查询只保留了赵安。

> 隐藏数据只在正式判研时自动载入。学生提交时只保留选定答案的一条 SELECT。若要在个人库中试跑，先单独运行一组建表和插入脚本，再运行查询。

## 判研核对清单

- [ ] 正确答案即使采用不同 SQL 写法，也能返回相同的列、行和顺序。
- [ ] 不符合题目要求的答案得分低于 60 分，并标记为「待老师查看」。
- [ ] 学生端看不到教师标准 SQL 和隐藏测试数据。教师端可查看已执行用例的差异。
- [ ] 复核前，暂定分不计入最终成绩。每题按最高已确认成绩汇总。

具体分数受评分权重及模型对题目要求、代码规范的判断影响，不以固定分数作为唯一验收条件。
