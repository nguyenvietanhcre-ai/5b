-- Stop new program rewards; retain every existing purchase, attribution and entitlement.
DROP TRIGGER IF EXISTS vip_purchase_apply;
CREATE TRIGGER vip_purchase_apply
AFTER INSERT ON vip_purchases
BEGIN
    UPDATE accounts
    SET vip_expires_at = strftime('%Y-%m-%dT%H:%M:%SZ',
        printf('%s-%02dT%s',
            strftime('%Y-%m', CASE WHEN vip_expires_at > NEW.confirmed_at THEN vip_expires_at ELSE NEW.confirmed_at END, '+7 hours', 'start of month', printf('+%d months', NEW.months)),
            MIN(
                CAST(strftime('%d', CASE WHEN vip_expires_at > NEW.confirmed_at THEN vip_expires_at ELSE NEW.confirmed_at END, '+7 hours') AS INTEGER),
                CAST(strftime('%d', CASE WHEN vip_expires_at > NEW.confirmed_at THEN vip_expires_at ELSE NEW.confirmed_at END, '+7 hours', 'start of month', printf('+%d months', (NEW.months) + 1), '-1 day') AS INTEGER)
            ),
            strftime('%H:%M:%S', CASE WHEN vip_expires_at > NEW.confirmed_at THEN vip_expires_at ELSE NEW.confirmed_at END, '+7 hours')
        ), '-7 hours')
    WHERE id = NEW.account_id;

    INSERT INTO notifications (account_id,kind,title,body,sender_name,sender_role,purchase_id,created_at)
    SELECT NEW.account_id,
        CASE WHEN (SELECT count(*) FROM vip_purchases WHERE account_id=NEW.account_id)=1
             THEN 'vip_subscription_success' ELSE 'vip_renewal_success' END,
        CASE WHEN (SELECT count(*) FROM vip_purchases WHERE account_id=NEW.account_id)=1
             THEN 'Đăng ký VIP thành công' ELSE 'Gia hạn VIP thành công' END,
        CASE WHEN (SELECT count(*) FROM vip_purchases WHERE account_id=NEW.account_id)=1
             THEN 'Bạn đã đăng ký VIP thành công. Thời hạn VIP đến '
             ELSE 'Bạn đã gia hạn VIP thành công. Thời hạn VIP mới đến ' END ||
             strftime('%d/%m/%Y %H:%M',vip_expires_at,'+7 hours') || ' (giờ Việt Nam).',
        '5BMath','system',NEW.id,NEW.confirmed_at
    FROM accounts WHERE id=NEW.account_id;
END;
