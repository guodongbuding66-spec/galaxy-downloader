'use client';

import { useState, useCallback, useRef, useLayoutEffect } from 'react';
import type { FFmpegStage, ProgressInfo } from '@/lib/ffmpeg';
import { sanitizeFilename } from '@/lib/utils';
import { useDictionary } from '@/i18n/client';
import { localizedMediaToolError } from '@/lib/media-tool-errors';

export type FFmpegStatus =
  | 'idle'
  | 'loading'
  | 'downloading'
  | 'converting'
  | 'reading-video'
  | 'reading-audio'
  | 'merging'
  | 'completed'
  | 'error';

export type FFmpegOutcome = 'completed' | 'error' | 'cancelled';

export interface UseFFmpegReturn {
  status: FFmpegStatus;
  progress: number;
  progressInfo: ProgressInfo | null;
  error: string | null;
  extractAudio: (videoUrl: string, title: string) => Promise<FFmpegOutcome>;
  extractAudioFromFile: (file: File, title?: string) => Promise<FFmpegOutcome>;
  mergeVideoAndAudio: (videoFile: File, audioFile: File, title?: string) => Promise<FFmpegOutcome>;
  reset: () => void;
  cancel: () => void;
}

export function useFFmpeg(): UseFFmpegReturn {
  const dict = useDictionary();
  const [status, setStatus] = useState<FFmpegStatus>('idle');
  const [progress, setProgress] = useState(0);
  const [progressInfo, setProgressInfo] = useState<ProgressInfo | null>(null);
  const [error, setError] = useState<string | null>(null);
  const activeTaskIdRef = useRef(0);
  const activeAbortControllerRef = useRef<AbortController | null>(null);
  const clearViewState = useCallback(() => {
    setStatus('idle');
    setProgress(0);
    setProgressInfo(null);
    setError(null);
  }, []);

  const isTaskActive = useCallback((taskId: number) => activeTaskIdRef.current === taskId, []);

  const applyIfActive = useCallback((taskId: number, update: () => void) => {
    if (!isTaskActive(taskId)) {
      return false;
    }

    update();
    return true;
  }, [isTaskActive]);

  const invalidateActiveTask = useCallback(() => {
    activeTaskIdRef.current += 1;
    activeAbortControllerRef.current?.abort();
    activeAbortControllerRef.current = null;
  }, []);

  const beginTask = useCallback(() => {
    invalidateActiveTask();
    const taskId = activeTaskIdRef.current;
    const abortController = new AbortController();

    activeAbortControllerRef.current = abortController;
    clearViewState();
    setStatus('loading');
    setProgress(5);

    return {
      taskId,
      signal: abortController.signal,
    };
  }, [clearViewState, invalidateActiveTask]);

  const completeTask = useCallback((taskId: number) => {
    applyIfActive(taskId, () => {
      activeTaskIdRef.current += 1; // Ignore any late worker progress after completion.
      activeAbortControllerRef.current = null;
      setStatus('completed');
      setProgress(100);
      setProgressInfo(null);
    });
    // Terminal state belongs to the task until an explicit reset/new task.
    // A transient toast/timer must never turn a completed job back into busy.
  }, [applyIfActive]);

  const cancel = useCallback(() => {
    invalidateActiveTask();

    clearViewState();
  }, [clearViewState, invalidateActiveTask]);

  const reset = useCallback(() => {
    invalidateActiveTask();
    clearViewState();
  }, [clearViewState, invalidateActiveTask]);

  useLayoutEffect(() => () => {
    invalidateActiveTask();
  }, [invalidateActiveTask]);

  const extractAudio = useCallback(async (videoUrl: string, title: string): Promise<FFmpegOutcome> => {
    const { taskId, signal } = beginTask();

    try {
      const { extractAudioFromVideo, downloadBlob } = await import('@/lib/ffmpeg');

      const audioBlob = await extractAudioFromVideo({
        videoUrl,
        signal,
        onProgress: (prog: number, stage: FFmpegStage, info?: ProgressInfo) => {
          applyIfActive(taskId, () => {
            setStatus(stage);
            setProgress(prog);
            if (info) {
              setProgressInfo(info);
            }
          });
        },
      });

      if (!isTaskActive(taskId)) {
        return 'cancelled';
      }

      // Trigger download
      downloadBlob(audioBlob, `${sanitizeFilename(title)}.mp3`);
      completeTask(taskId);
      return 'completed';

    } catch (err) {
      if (signal.aborted || !isTaskActive(taskId)) return 'cancelled';
      activeTaskIdRef.current += 1;
      activeAbortControllerRef.current = null;

      console.error('Extract audio error:', err);
      setStatus('error');
      const errorMessage = localizedMediaToolError(err, dict) ?? dict.errors.downloadError;
      setError(errorMessage);
      return 'error';
    }
  }, [applyIfActive, beginTask, completeTask, isTaskActive, dict]);

  const extractAudioFromFile = useCallback(async (file: File, title?: string): Promise<FFmpegOutcome> => {
    const { taskId, signal } = beginTask();

    try {
      const { extractAudioFromVideo, downloadBlob } = await import('@/lib/ffmpeg');

      const outputTitle = title || file.name.replace(/\.[^.]+$/, '') || 'output';

      const audioBlob = await extractAudioFromVideo({
        videoFile: file,
        signal,
        onProgress: (prog: number, stage: FFmpegStage, info?: ProgressInfo) => {
          applyIfActive(taskId, () => {
            setStatus(stage);
            setProgress(prog);
            if (info) {
              setProgressInfo(info);
            }
          });
        },
      });

      if (!isTaskActive(taskId)) return 'cancelled';

      downloadBlob(audioBlob, `${sanitizeFilename(outputTitle)}.mp3`);
      completeTask(taskId);
      return 'completed';

    } catch (err) {
      if (signal.aborted || !isTaskActive(taskId)) return 'cancelled';
      activeTaskIdRef.current += 1;
      activeAbortControllerRef.current = null;
      console.error('Extract audio from file error:', err);
      setStatus('error');
      const errorMessage = localizedMediaToolError(err, dict) ?? dict.errors.downloadError;
      setError(errorMessage);
      return 'error';
    }
  }, [applyIfActive, beginTask, completeTask, isTaskActive, dict]);

  const mergeVideoAndAudio = useCallback(async (videoFile: File, audioFile: File, title?: string): Promise<FFmpegOutcome> => {
    const { taskId, signal } = beginTask();

    try {
      const { mergeVideoAudio, downloadBlob } = await import('@/lib/ffmpeg');
      const outputTitle = title || videoFile.name.replace(/\.[^.]+$/, '') || 'merged-video';

      const mergedBlob = await mergeVideoAudio({
        videoFile,
        audioFile,
        signal,
        onProgress: (prog: number, stage: FFmpegStage, info?: ProgressInfo) => {
          applyIfActive(taskId, () => {
            setStatus(stage);
            setProgress(prog);
            if (info) {
              setProgressInfo(info);
            }
          });
        },
      });

      if (!isTaskActive(taskId)) {
        return 'cancelled';
      }

      downloadBlob(mergedBlob, `${sanitizeFilename(outputTitle)}.mp4`);
      completeTask(taskId);
      return 'completed';
    } catch (err) {
      if (signal.aborted || !isTaskActive(taskId)) return 'cancelled';
      activeTaskIdRef.current += 1;
      activeAbortControllerRef.current = null;

      console.error('Merge video and audio error:', err);
      setStatus('error');
      const errorMessage = localizedMediaToolError(err, dict) ?? dict.errors.downloadError;
      setError(errorMessage);
      return 'error';
    }
  }, [applyIfActive, beginTask, completeTask, isTaskActive, dict]);

  return { status, progress, progressInfo, error, extractAudio, extractAudioFromFile, mergeVideoAndAudio, reset, cancel };
}
