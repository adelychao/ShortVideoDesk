from datetime import datetime, timezone

from app.workbench.video_notes import render_video_notes


def test_video_notes_use_overview_and_reference_comment_artifacts():
    content, _ = render_video_notes(
        title='标题', platform='douyin', source_id='123', source_url='https://example.com',
        author='作者', published_at=None, archived_at=None,
        transcript_markdown='## 校对文案\n正文', transcript_artifact_id='transcript',
        source_artifact_ids=['metadata', 'analysis'], comments_markdown=None,
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        archive_metadata={
            'duration_seconds': 410.5,
            'width': 1920,
            'height': 1080,
            'full_decode_verified': True,
            'description': '标题 先介绍原因。再说做法。最后谈收获。内容导航00:00 开始01:20 继续',
        },
        comment_analysis_markdown='# 评论精选与摘要\n\n## 主题\n\n- 测试主题',
    )
    text = content.decode('utf-8')
    assert '# 标题 · 视频速览' in text
    assert '6:50' in text and '1920×1080' in text
    assert '## 一句话概括\n\n先介绍原因。' in text
    assert '- 再说做法。' in text and '- 最后谈收获。' in text
    assert '| 00:00 | 开始 |' in text and '| 01:20 | 继续 |' in text
    assert '评论精选与摘要：已单独归档' in text
    assert '测试主题' not in text


def test_initial_notes_summarize_video_and_link_comment_artifacts():
    from app.workbench.video_notes import render_initial_video_notes
    text = render_initial_video_notes(
        comments_markdown='# 标题 · 视频资料\n\n## 评论\n\n一条评论',
        archive_metadata={
            'title': '视频标题',
            'author': '作者甲',
            'duration_seconds': 31,
            'width': 1920,
            'height': 1080,
            'description': '视频标题 先讲起因。再讲过程。最后说明结果。内容导航00:00 起因01:00 过程',
        },
        comment_analysis_markdown='# 评论精选与摘要\n\n## 主题\n\n- 想法',
    ).decode('utf-8')
    assert '# 视频标题 · 视频速览' in text
    assert '作者甲' in text and '0:31' in text and '1920×1080' in text
    assert '## 一句话概括\n\n先讲起因。' in text
    assert '- 再讲过程。' in text and '- 最后说明结果。' in text
    assert '| 00:00 | 起因 |' in text and '| 01:00 | 过程 |' in text
    assert '评论资料：已单独归档' in text and '评论精选与摘要：已单独归档' in text
    assert '一条评论' not in text and '想法' not in text
