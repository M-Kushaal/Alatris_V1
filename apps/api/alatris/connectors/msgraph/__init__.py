"""Microsoft Graph connector (Phase 4 §2.4).

Mirrors the Google connector 1:1 — direct-connect OAuth (MS identity v2.0,
read-only + ``offline_access``), Outlook/Exchange mail (conversation = thread),
ongoing ``messages/delta`` sync, and OneDrive/SharePoint files + Teams meeting
transcripts. It reuses the SAME shared machinery the Google connector does:
the ingest-mailbox MIME parser + ``ingest_mail_item``, ``scoping.route_message`` /
``create_suggestion`` / ``upsert_participants``, ``run_item_pipeline``,
``SyncState``, and ``ConversationSubscription`` — none of which are edited here.
"""
