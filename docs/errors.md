1. 订单级联删除对交易流水的影响
    逻辑设计中，orders.user_id 外键定义为 ON DELETE CASCADE，即删除用户时会删除其所有订单。

    但 transactions 表中的 related_id 会引用订单号，且未设置外键约束。一旦订单被级联删除，流水中的 related_id 就会成为悬挂引用，追溯骑行消费时就会断链。

    建议：若确实需要级联删除订单，则应将交易流水中对应订单的记录也一并处理，或将外键策略改为 ON DELETE SET NULL，并注明如此选择的业务含义。
2. 金额字段类型不一致
    物理设计要求：“金额相关字段统一使用 DECIMAL 以避免浮点误差”。

    系统实现的 User 模型中，balance 字段却定义为 float：

    建议：在 SQLModel 中使用 Decimal 并配合 sa_column=Column(Numeric(...))，或导入 decimal.Decimal。