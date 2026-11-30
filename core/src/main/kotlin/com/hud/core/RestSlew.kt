package com.hud.core

/**
 * 静置电压的"按里程预算限跌"（v1.0.71）。
 *
 * 现场证据（11-26 傍晚那一箱电，唯一一条从 72V 一路骑到 62V 的连续记录）：
 *
 *   17:02 停稳 74s → 71.97V
 *   17:12 骑走 2.7km → 17:14 停稳 74s → **68.97V**（跌 3.0V）
 *   17:39 又骑 4.6km → 17:43 停稳 118s → **70.19V**（比 2.7km 前还高 1.2V）
 *
 * 同一箱电、只多跑了 4.6km，电压反而涨回来 —— 说明 17:14 那个 68.97V 不是开路电压，
 * 是铅酸刚停下还在"回弹"（端电压要 5–10 分钟才接近 OCV），或者带载余温没散。
 * 一整段里这类假低值有 4 个，最大低 1.2–2.5V，折算成电量就是 10–17 点。
 *
 * 物理约束：电压只能随里程往下走，**每公里掉多少是有上限的**。
 * 实测这辆车中段 0.34V/km（27.8km 掉 9.6V），末端会陡一些（<68V 约 0.8V/km）。
 * 所以规则：新读数比"上次可信静置值 − 预算 − 噪声余量"还低，就按预算托住。
 *
 * 只做"托底"，从不往上抬 —— 往上的情形（补电、长停回弹）交给账本和满电锚点处理。
 */
object RestSlew {

    /** 静置读数本身的噪声余量（同一段静置的 p90−p10 实测 0.03–0.5V，留一倍） */
    const val SLACK_V: Float = 0.6f

    /**
     * 每公里允许跌多少伏，按电压水平分段。
     *
     * 铅酸放电曲线越到末端越陡：72V 以上平（0.45），68V 以下开始塌（0.95）。
     * 用 11-26 的实测点标定：65.12V→62.29V 走了 3.4km（0.83V/km），
     * 若按 0.45 算就会被误托 0.7V，所以末端必须放宽。
     */
    fun vPerKm(level: Float): Float = when {
        level >= 74f -> 0.45f
        level >= 72f -> 0.55f
        level >= 68f -> 0.70f
        else -> 0.95f
    }

    /** 走了 [km] 之后，静置电压的下限（不得低于此值） */
    fun floor(prevV: Float, km: Float): Float {
        if (prevV.isNaN() || km.isNaN() || km <= 0f) return Float.NaN
        return prevV - vPerKm(prevV) * km - SLACK_V
    }

    /** 返回应当采用的静置电压（不低于按里程推算的下限）。 */
    fun apply(prevV: Float, km: Float, v: Float): Float {
        val f = floor(prevV, km)
        if (f.isNaN() || v.isNaN()) return v
        return if (v < f) f else v
    }
}
