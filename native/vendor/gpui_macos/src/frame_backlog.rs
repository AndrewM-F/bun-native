//! The paravirtual Metal layer can block the foreground thread for a whole
//! refresh in nextDrawable. A CV tick already waiting when draw returns can
//! immediately re-enter that wait, starving work queued behind it (#983).
use std::time::{Duration, Instant};

#[derive(Default)]
pub(crate) struct FrameBacklog {
    long_draws: u8,
    last_end: Option<Instant>,
}

impl FrameBacklog {
    pub(crate) fn record(&mut self, start: Instant, end: Instant) {
        if end.duration_since(start) >= Duration::from_millis(8) {
            self.long_draws = self.long_draws.saturating_add(1);
            self.last_end = Some(end);
        } else {
            *self = Self::default();
        }
    }

    /// Give other foreground work one turn only after sustained pressure.
    /// An idle interval or a deferral begins a fresh observation window.
    pub(crate) fn should_defer(&mut self, tick: Instant) -> bool {
        if self
            .last_end
            .is_none_or(|end| tick.duration_since(end) > Duration::from_millis(1))
        {
            *self = Self::default();
            return false;
        }
        if self.long_draws < 8 {
            return false;
        }
        *self = Self::default();
        true
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn draw(backlog: &mut FrameBacklog, now: &mut Instant, duration_us: u64, gap_us: u64) -> bool {
        let end = *now + Duration::from_micros(duration_us);
        backlog.record(*now, end);
        *now = end + Duration::from_micros(gap_us);
        backlog.should_defer(*now)
    }

    #[test]
    fn defers_only_the_eighth_consecutive_backlogged_tick() {
        let mut now = Instant::now();
        let mut backlog = FrameBacklog::default();
        assert!(!backlog.should_defer(now));
        for i in 1..=17 {
            assert_eq!(draw(&mut backlog, &mut now, 8_000, 1_000), i % 8 == 0);
        }
    }

    #[test]
    fn short_draw_or_idle_interval_ends_the_streak() {
        let mut now = Instant::now();
        let mut backlog = FrameBacklog::default();
        for (duration, gap) in [(7_999, 0), (16_000, 1_001)] {
            for _ in 0..7 {
                assert!(!draw(&mut backlog, &mut now, 16_000, 100));
            }
            assert!(!draw(&mut backlog, &mut now, duration, gap));
        }
        assert!(!draw(&mut backlog, &mut now, 16_000, 0));
    }
}
