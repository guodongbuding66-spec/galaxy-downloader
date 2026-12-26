'use client';
import { useEffect, useRef, useState } from 'react';
import { cn } from '@/lib/utils';
import { ADSENSE_CLIENT_ID, AD_MIN_HEIGHT } from '@/lib/constants';
import { adSlotPresentation, shouldCollapseAdSlot } from '@/lib/ad-slot-presentation';

declare global {
  interface Window {
    adsbygoogle?: unknown[];
  }
}

interface SideRailAdProps {
  slot: string;
  className?: string;
  minHeight?: number;
  height?: number;
  format?: 'auto' | 'rectangle';
}

export function SideRailAd({
  slot,
  className,
  minHeight = AD_MIN_HEIGHT,
  height,
  format = 'auto',
}: SideRailAdProps) {
  const adRef = useRef<HTMLModElement | null>(null);
  const reservationRef = useRef<HTMLDivElement | null>(null);
  const initializedRef = useRef(false);
  const [collapsed, setCollapsed] = useState(false);
  const hasFixedHeight = typeof height === 'number';

  useEffect(() => {
    if (!adRef.current || !reservationRef.current) {
      return;
    }

    const el = adRef.current;
    const reservation = reservationRef.current;
    let rafId: number | null = null;
    let disposed = false;

    const currentPresentation = () => adSlotPresentation(
      el.getAttribute('data-ad-status'),
      document.querySelector('script[data-adsense-loader="deferred"]')?.getAttribute('data-adsense-load-state') ?? null,
    );

    const updateReservation = () => {
      if (disposed) return;
      // The provider may shrink the <ins> itself to zero while the
      // reservation is still visible. Judge the space we own, not its contents.
      const rect = reservation.getBoundingClientRect();
      const intersects = rect.height > 0 && rect.bottom > 0 && rect.top < window.innerHeight;
      const presentation = currentPresentation();
      setCollapsed((previous) => shouldCollapseAdSlot(presentation, intersects, previous));
    };

    const hasRenderableSize = () => {
      if (!document.contains(el)) {
        return false;
      }
      const style = window.getComputedStyle(el);
      if (style.display === 'none' || style.visibility === 'hidden') {
        return false;
      }
      const rect = el.getBoundingClientRect();
      return rect.width > 0 && rect.height > 0;
    };

    const tryInitAd = () => {
      const presentation = currentPresentation();
      if (disposed || initializedRef.current || !hasRenderableSize()
        || presentation === 'unfilled' || presentation === 'unavailable'
        || presentation === 'filled' || presentation === 'optimized') {
        return;
      }
      if (el.getAttribute('data-adsbygoogle-status') === 'done') {
        initializedRef.current = true;
        return;
      }
      try {
        (window.adsbygoogle = window.adsbygoogle || []).push({});
        initializedRef.current = true;
      } catch (error) {
        console.error('AdSense error:', error);
      }
    };

    const scheduleInit = () => {
      if (disposed) {
        return;
      }
      if (rafId !== null) {
        cancelAnimationFrame(rafId);
      }
      rafId = requestAnimationFrame(() => {
        rafId = null;
        tryInitAd();
      });
    };

    // Avoid pushing when element is hidden/collapsed by responsive layout.
    const resizeObserver = new ResizeObserver(() => {
      updateReservation();
      scheduleInit();
    });
    resizeObserver.observe(el);
    resizeObserver.observe(reservation);

    const intersectionObserver = new IntersectionObserver((entries) => {
      updateReservation();
      if (entries[0]?.isIntersecting) {
        scheduleInit();
      }
    });
    intersectionObserver.observe(reservation);

    const fillObserver = new MutationObserver(() => {
      updateReservation();
      scheduleInit();
    });
    fillObserver.observe(el, { attributes: true, attributeFilter: ['data-ad-status'] });
    fillObserver.observe(document.head, {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: ['data-adsense-load-state'],
    });

    const onResize = () => {
      updateReservation();
      scheduleInit();
    };
    window.addEventListener('resize', onResize);
    updateReservation();
    scheduleInit();

    return () => {
      disposed = true;
      if (rafId !== null) {
        cancelAnimationFrame(rafId);
      }
      window.removeEventListener('resize', onResize);
      resizeObserver.disconnect();
      intersectionObserver.disconnect();
      fillObserver.disconnect();
    };
  }, [slot]);

  const heightStyle = hasFixedHeight
    ? { height: `${height}px` }
    : { minHeight: `${minHeight}px` };

  return (
    <div
      ref={reservationRef}
      data-ad-slot-collapsed={collapsed ? 'true' : undefined}
      hidden={collapsed}
      className={cn('w-full overflow-hidden', className)}
      style={collapsed ? { display: 'none' } : heightStyle}
    >
      <ins
        ref={adRef}
        className="adsbygoogle block"
        style={{ display: 'block', width: '100%', ...heightStyle }}
        data-ad-client={ADSENSE_CLIENT_ID}
        data-ad-slot={slot}
        data-ad-format={hasFixedHeight ? 'rectangle' : format}
        data-ad-test={process.env.NODE_ENV === 'development' ? 'on' : undefined}
        data-full-width-responsive={hasFixedHeight ? undefined : 'true'}
      />
    </div>
  );
}
