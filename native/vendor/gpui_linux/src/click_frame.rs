//! One early frame opportunity for a visible X11 window's next click update.
//! Owned by its periodic refresh registration. Hiding or closing the window
//! drops the owner, including queued work, even if its XID is later reused.

use std::{
    cell::Cell,
    rc::{Rc, Weak},
    time::{Duration, Instant},
};

pub(crate) struct ClickFrames {
    period: Duration,
    pending: Cell<Option<Instant>>,
    next_allowed: Cell<Option<Instant>>,
    client_pending: Rc<Cell<bool>>,
}

/// A single-use hint. Holding one keeps neither the window nor its client alive.
pub struct ClickFrame {
    owner: Weak<ClickFrames>,
    expires: Instant,
}

impl ClickFrames {
    pub(crate) fn new(period: Duration, client_pending: Rc<Cell<bool>>) -> Rc<Self> {
        Rc::new(Self {
            period,
            pending: Cell::new(None),
            next_allowed: Cell::new(None),
            client_pending,
        })
    }

    pub(crate) fn release(self: &Rc<Self>, now: Instant) -> ClickFrame {
        ClickFrame {
            owner: Rc::downgrade(self),
            expires: now + self.period.min(Duration::from_millis(17)),
        }
    }

    pub(crate) fn pending(&self) -> bool {
        self.pending.get().is_some()
    }

    pub(crate) fn take_due(&self, now: Instant) -> bool {
        if self.pending.take().is_none_or(|expires| now >= expires)
            || self.next_allowed.get().is_some_and(|next| now < next)
        {
            return false;
        }
        // At most one extra opportunity per refresh interval, even when
        // many clicks arrive. The regular timer is never shifted or skipped.
        self.next_allowed.set(Some(now + self.period));
        true
    }
}

impl ClickFrame {
    /// Call after committing the first batch following the click. The client
    /// consumes the hint outside the foreground runnable, after GPUI updates.
    pub fn request(self) {
        self.request_at(Instant::now());
    }

    fn request_at(self, now: Instant) {
        if now < self.expires
            && let Some(owner) = self.owner.upgrade()
        {
            owner.pending.set(Some(self.expires));
            owner.client_pending.set(true);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn requests_coalesce_and_rapid_input_cannot_starve_the_regular_timer() {
        let pending = Rc::new(Cell::new(false));
        let period = Duration::from_millis(8);
        let frames = ClickFrames::new(period, pending.clone());
        let start = Instant::now();
        let first = frames.release(start);
        assert!(!pending.get());
        first.request_at(start);
        frames.release(start).request_at(start);
        assert!(pending.get() && frames.pending());
        assert!(frames.take_due(start));
        assert!(!frames.take_due(start));
        let early = start + period / 2;
        frames.release(early).request_at(early);
        assert!(!frames.take_due(early));
        assert!(!frames.pending());
        let next = start + period;
        frames.release(next).request_at(next);
        assert!(frames.take_due(next));
    }

    #[test]
    fn late_batch_or_late_dispatch_falls_back_to_the_normal_frame() {
        for (period_ms, limit_ms) in [(8, 8), (16, 16), (100, 17)] {
            let pending = Rc::new(Cell::new(false));
            let frames = ClickFrames::new(Duration::from_millis(period_ms), pending.clone());
            let start = Instant::now();
            let limit = start + Duration::from_millis(limit_ms);
            frames.release(start).request_at(limit);
            assert!(!pending.get() && !frames.pending());
            frames.release(start).request_at(start);
            assert!(!frames.take_due(limit));
            assert!(!frames.pending());
        }
    }

    #[test]
    fn hiding_or_closing_cannot_transfer_work_to_a_new_registration() {
        let pending = Rc::new(Cell::new(false));
        let period = Duration::from_millis(16);
        let old = ClickFrames::new(period, pending.clone());
        let other = ClickFrames::new(period, pending.clone());
        let start = Instant::now();
        let stale = old.release(start);
        old.release(start).request_at(start);
        drop(old);
        let replacement = ClickFrames::new(period, pending.clone());
        pending.set(false);
        stale.request();
        assert!(!pending.get());
        other.release(start).request_at(start);
        assert!(!replacement.take_due(start));
        assert!(other.take_due(start));
    }
}
