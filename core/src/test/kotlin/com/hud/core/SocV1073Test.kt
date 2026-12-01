package com.hud.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * v1.0.73 减法重构的口径契约（电脑上跑，不需要车）。
 *
 * 用与 BleService 主 tick 相同的算法类组合，端到端验证：
 *  1. 静置 → quietFilter 中位数电压直接查表，**不被旧账本锚点夹紧**；
 *  2. 骑行 → SocTracker.predict 里程推算，重负载压低的端电压不影响结果；
 *  3. 无锚点 → predict 给 NaN 时用补偿电压兜底；
 *  4. 停车弛豫回弹 → 中位数窗把缓慢回升平滑掉，不出现单帧大跳。
 */
class SocV1073Test {

    private val soc = SocModel()

    /** 复刻 BleService 的静置决策：restV 中位数 → 直接查表，账本不夹。 */
    private fun restDecision(quiet: VoltFilter, now: Long): Float =
        soc.soc(quiet.value(now))

    /** 复刻 BleService 的骑行决策：predict 优先，NaN 才补偿电压兜底。 */
    private fun rideDecision(tracker: SocTracker, tripKm: Float, dispV: Float, sag: Float): Float {
        val p = tracker.predict(tripKm)
        return if (p.isNaN()) soc.soc(dispV + sag) else p
    }

    @Test
    fun `静置电压直接查表不被旧锚点夹紧`() {
        // 旧账本焊在 40%（比如上一次坏数据留下的锚点）
        val tracker = SocTracker()
        tracker.anchorRest(0L, 40f, 0f)

        // 此刻静置电压说真话：77.3V → 94%
        val quiet = VoltFilter(15_000L, 80, 0.5)
        var now = 0L
        repeat(8) {
            now += 1_000L
            quiet.add(now, 77.3f)
        }
        val shown = restDecision(quiet, now)

        // 必须跟随电压到 94，而不是被旧锚点按在 40
        assertEquals(94f, shown, 1f)
        assertTrue("静置读数应自由上抬，远离旧锚点", shown - 40f > 40f)
    }

    @Test
    fun `骑行按里程推算不受重负载低压影响`() {
        // 90% 锚点起步
        val tracker = SocTracker()
        tracker.anchorRest(0L, 90f, 0f)

        // 跑到 10km，重负载把端电压压到 70V（查表仅约 24%）
        val dispV = 70f
        val byVoltage = soc.soc(dispV)
        val shown = rideDecision(tracker, 10f, dispV, 0f)

        // 里程推算：90 − 1.25×10 = 77.5，与被压低的电压无关
        assertEquals(77.5f, shown, 1f)
        assertTrue("骑行读数不应被带载低压拖下去", shown - byVoltage > 40f)
    }

    @Test
    fun `无锚点时用补偿电压兜底而不是 NaN`() {
        val tracker = SocTracker()   // 从没锚定过
        assertTrue(tracker.predict(5f).isNaN())

        val shown = rideDecision(tracker, 5f, 72f, 1f)   // 72 + 1 = 73V

        // 兜底：soc(73) ≈ 57，是一个有效起点而非 NaN
        assertTrue("兜底必须给出有效数字", !shown.isNaN())
        assertEquals(57f, shown, 2f)
    }

    @Test
    fun `停车弛豫回弹被中位数窗平滑`() {
        val quiet = VoltFilter(15_000L, 80, 0.5)
        // 停车后电压从 73.6 缓慢回升到 76.8（16 帧，约 8 秒）
        var prev = Float.NaN
        var maxJump = 0f
        var now = 0L
        for (i in 0..15) {
            now += 500L
            val v = 73.6f + (76.8f - 73.6f) * i / 15f
            quiet.add(now, v)
            val cur = soc.soc(quiet.value(now))
            if (!prev.isNaN()) maxJump = maxOf(maxJump, kotlin.math.abs(cur - prev))
            prev = cur
        }
        // 中位数窗把回弹摊平：相邻上屏变化远小于"急着查表"的 24 点跳变
        assertTrue("相邻帧最大跳变应被平滑，实际=$maxJump", maxJump < 8f)
    }
}
