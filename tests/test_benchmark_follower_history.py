from backend_app.modules.benchmark import repository


def test_daily_counts_use_beijing_date_and_latest_valid_observation(tmp_path):
    db = tmp_path / "followers.db"
    account = repository.upsert_account(db, "author", str)
    for observed_at, count in [
        ("2026-11-20T15:59:00+00:00", 0),
        ("2026-11-20T16:00:00+00:00", "1.1万"),
        ("2026-11-21T06:00:00+00:00", "1.2万"),
        ("2026-11-21T04:00:00+00:00", "1.1万"),
        ("2026-11-21T16:00:00+00:00", "--"),
    ]:
        repository.save_sync(db, account, {"followers_observed_at": observed_at, "followers_count": count})
    assert repository.list_follower_history(db, account) == [
        {"day": "2026-11-21", "followers_count": "1.2万"},
        {"day": "2026-11-20", "followers_count": "0"},
    ]
    assert repository.list_accounts(db)[0]["followers_count"] == "1.2万"
    repository.delete_account_cascade(db, account)
    assert repository.list_follower_history(db, account) == []


def test_single_video_import_does_not_date_old_count_as_today(tmp_path):
    db = tmp_path / "followers.db"
    homepage = "https://www.douyin.com/user/test-author"
    account = repository.upsert_account(db, homepage, str)
    repository.save_sync(db, account, {"followers_count": "1万", "followers_observed_at": "2020-01-01T00:00:00Z"})
    repository.save_single_video(db, {"homepage_url": homepage, "videos": []})
    assert repository.list_follower_history(db, account) == [{"day": "2020-01-01", "followers_count": "1万"}]
