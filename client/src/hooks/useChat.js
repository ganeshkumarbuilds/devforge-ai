import { useCallback, useEffect, useRef, useState } from 'react';
import { useToast } from '../context/ToastContext';
import { chatApi } from '../api/chat';

let tempId = 0;
const nextTempId = () => `temp-${Date.now()}-${tempId++}`;

export function useChat() {
  const [conversations, setConversations] = useState([]);
  const [conversationsLoading, setConversationsLoading] = useState(true);
  const [activeId, setActiveId] = useState(null);
  const [conversation, setConversation] = useState(null);
  const [messages, setMessages] = useState([]);
  const [messagesLoading, setMessagesLoading] = useState(false);
  const [streaming, setStreaming] = useState(false);
  const [creating, setCreating] = useState(false);
  const abortRef = useRef(null);
  const selection = useRef(0);
  const listing = useRef(0);
  const toast = useToast();

  const loadConversations = useCallback(async () => {
    const version = ++listing.current;
    try {
      setConversationsLoading(true);
      const data = await chatApi.listConversations();
      if (listing.current === version) setConversations(data.conversations || []);
    } catch {
      if (listing.current === version) toast.error('Failed to load conversations');
    } finally {
      if (listing.current === version) setConversationsLoading(false);
    }
  }, [toast]);

  useEffect(() => {
    loadConversations();
  }, [loadConversations]);

  useEffect(() => {
    const activeSelection = selection;
    const activeListing = listing;
    return () => {
      ++activeSelection.current;
      ++activeListing.current;
      if (abortRef.current) abortRef.current.abort();
    };
  }, []);

  const upsertConversationInList = useCallback((updated) => {
    setConversations((prev) => {
      const exists = prev.some((c) => c.id === updated.id);
      if (exists) return prev.map((c) => (c.id === updated.id ? { ...c, ...updated } : c));
      return [updated, ...prev];
    });
  }, []);

  const openConversation = useCallback(async (id) => {
    if (abortRef.current) abortRef.current.abort();
    const version = ++selection.current;
    setConversation(null);
    setActiveId(id);
    setMessages([]);
    setMessagesLoading(true);
    try {
      const data = await chatApi.getConversation(id);
      if (version !== selection.current) return;
      setConversation(data.conversation);
      setMessages(data.messages);
      upsertConversationInList(data.conversation);
    } catch (err) {
      if (version !== selection.current) return;
      setActiveId(null);
      toast.error('Could not load conversation', err.message);
      setMessages([]);
    } finally {
      if (version === selection.current) setMessagesLoading(false);
    }
  }, [upsertConversationInList, toast]);

  const createConversation = useCallback(async (title) => {
    const data = await chatApi.createConversation(title ? { title } : {});
    setConversations((prev) => [data.conversation, ...prev]);
    return data.conversation;
  }, []);

  const newConversation = useCallback(async () => {
    if (abortRef.current) abortRef.current.abort();
    const version = ++selection.current;
    setMessagesLoading(false);
    setCreating(true);
    try {
      const created = await createConversation();
      if (version !== selection.current) return created;
      setActiveId(created.id);
      setConversation(created);
      setMessages([]);
      return created;
    } finally {
      setCreating(false);
    }
  }, [createConversation]);

  const renameConversation = useCallback(
    async (id, title) => {
      const data = await chatApi.renameConversation(id, title);
      upsertConversationInList(data.conversation);
      setConversation(prev => prev?.id === id ? data.conversation : prev);
    },
    [upsertConversationInList]
  );

  const deleteConversation = useCallback(
    async (id) => {
      const version = selection.current;
      await chatApi.deleteConversation(id);
      setConversations((prev) => prev.filter((c) => c.id !== id));
      if (activeId === id && selection.current === version) {
        ++selection.current;
        abortRef.current?.abort();
        setMessagesLoading(false);
        setActiveId(null);
        setConversation(null);
        setMessages([]);
      }
    },
    [activeId]
  );

  const send = useCallback(
    async (content) => {
      if (streaming || creating || messagesLoading || abortRef.current) return;

      const version = selection.current;
      let conversationId = activeId;
      if (!conversationId) {
        setCreating(true);
        try {
          const created = await createConversation();
          if (selection.current !== version) return;
          conversationId = created.id;
          setActiveId(created.id);
          setConversation(created);
        } catch (err) {
          toast.error('Conversation failed', err.message);
          return;
        } finally {
          setCreating(false);
        }
      }

      const userMessage = { id: nextTempId(), role: 'user', content, createdAt: new Date().toISOString() };
      const assistantMessage = { id: nextTempId(), role: 'assistant', content: '', createdAt: new Date().toISOString() };

      setMessages((prev) => [...prev, userMessage, assistantMessage]);
      setStreaming(true);

      const controller = new AbortController();
      abortRef.current = controller;

      let streamError = null;

      try {
        await chatApi.sendMessage(
          conversationId,
          content,
          {
            onEvent: (payload) => {
              if (selection.current !== version || controller.signal.aborted) return;
              if (payload.delta) {
                setMessages((prev) =>
                  prev.map((m) => (m.id === assistantMessage.id ? { ...m, content: m.content + payload.delta } : m))
                );
              } else if (payload.done) {
                setMessages((prev) =>
                  prev.map((m) => (m.id === assistantMessage.id ? { ...payload.message, content: m.content } : m))
                );
                setConversation((prev) =>
                  prev && prev.id === conversationId ? { ...prev, updatedAt: new Date().toISOString() } : prev
                );
              } else if (payload.error) {
                streamError = payload.error;
              } else if (payload.waiting) {
                setMessages((prev) =>
                  prev.map((m) =>
                    m.id === assistantMessage.id ? { ...m, waiting: payload, error: null } : m
                  )
                );
              }
            },
          },
          controller.signal
        );
      } catch (err) {
        streamError = err.status === 499 ? 'Response stopped' : err.message;
      } finally {
        abortRef.current = null;
        setStreaming(false);
        if (streamError) {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantMessage.id
                ? { ...m, error: streamError, content: m.content || 'Sorry, I could not generate a response.' }
                : m
            )
          );
        }
        if (selection.current === version) loadConversations();
      }
    },
    [activeId, streaming, creating, messagesLoading, createConversation, loadConversations, toast]
  );

  const stop = useCallback(() => {
    if (abortRef.current) abortRef.current.abort();
  }, []);

  return {
    conversations,
    conversationsLoading,
    activeId,
    conversation,
    messages,
    messagesLoading,
    streaming,
    creating,
    loadConversations,
    openConversation,
    createConversation,
    newConversation,
    renameConversation,
    deleteConversation,
    send,
    stop,
  };
}
