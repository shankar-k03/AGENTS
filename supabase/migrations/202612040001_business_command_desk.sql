-- ImportProfit AI: additive foundations for inventory, approvals, AI history,
-- notifications, and automation. Apply only after reviewing against the live DB.
BEGIN;

CREATE TABLE IF NOT EXISTS public.suppliers (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    name text NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 200),
    email text,
    phone text,
    website text,
    address text,
    notes text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS suppliers_user_name_unique_idx
    ON public.suppliers(user_id, lower(trim(name)));
CREATE INDEX IF NOT EXISTS suppliers_user_name_idx
    ON public.suppliers(user_id, name);

CREATE TABLE IF NOT EXISTS public.business_requests (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    idempotency_key uuid NOT NULL,
    request_type text NOT NULL CHECK (request_type IN ('sale', 'purchase')),
    payload_hash text NOT NULL,
    response jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (user_id, idempotency_key)
);

ALTER TABLE public.products
    ADD COLUMN IF NOT EXISTS landed_cost_per_unit numeric(14, 2),
    ADD COLUMN IF NOT EXISTS archived_at timestamptz;

ALTER TABLE public.sales
    ADD COLUMN IF NOT EXISTS unit_cost_snapshot numeric(14, 2),
    ADD COLUMN IF NOT EXISTS gross_profit numeric(14, 2);

ALTER TABLE public.purchases
    ADD COLUMN IF NOT EXISTS landed_cost_per_unit numeric(14, 2);

CREATE TABLE IF NOT EXISTS public.inventory_movements (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    product_id uuid NOT NULL REFERENCES public.products(id) ON DELETE RESTRICT,
    movement_type text NOT NULL CHECK (movement_type IN ('purchase', 'sale', 'adjustment', 'return')),
    quantity_delta integer NOT NULL CHECK (quantity_delta <> 0),
    unit_cost numeric(14, 2),
    reference_type text,
    reference_id uuid,
    note text,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS inventory_movements_user_created_idx
    ON public.inventory_movements(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS inventory_movements_product_created_idx
    ON public.inventory_movements(product_id, created_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS inventory_movements_opening_once_idx
    ON public.inventory_movements(user_id, product_id)
    WHERE reference_type = 'opening_stock';

-- Seed a single opening balance for existing stock and capture stock on future
-- direct product inserts (including CSV imports) in the same transaction.
INSERT INTO public.inventory_movements (
    user_id, product_id, movement_type, quantity_delta, unit_cost,
    reference_type, reference_id, note
)
SELECT user_id, id, 'adjustment', stock_quantity,
       COALESCE(landed_cost_per_unit, purchase_cost),
       'opening_stock', id, 'Opening stock captured by migration'
  FROM public.products
 WHERE stock_quantity > 0
ON CONFLICT DO NOTHING;

CREATE OR REPLACE FUNCTION public.capture_importprofit_opening_stock()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
BEGIN
    IF COALESCE(NEW.stock_quantity, 0) > 0 THEN
        INSERT INTO public.inventory_movements (
            user_id, product_id, movement_type, quantity_delta, unit_cost,
            reference_type, reference_id, note
        ) VALUES (
            NEW.user_id, NEW.id, 'adjustment', NEW.stock_quantity,
            COALESCE(NEW.landed_cost_per_unit, NEW.purchase_cost),
            'opening_stock', NEW.id, 'Initial product stock'
        ) ON CONFLICT DO NOTHING;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS importprofit_capture_opening_stock ON public.products;
CREATE TRIGGER importprofit_capture_opening_stock
AFTER INSERT ON public.products
FOR EACH ROW EXECUTE FUNCTION public.capture_importprofit_opening_stock();

CREATE TABLE IF NOT EXISTS public.approvals (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    action text NOT NULL CHECK (length(trim(action)) BETWEEN 1 AND 200),
    details jsonb NOT NULL DEFAULT '{}'::jsonb,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'rejected', 'cancelled')),
    execution_status text NOT NULL DEFAULT 'not_started'
        CHECK (execution_status IN ('not_started', 'running', 'succeeded', 'failed', 'not_applicable')),
    requested_by uuid REFERENCES auth.users(id) ON DELETE SET NULL,
    decided_by uuid REFERENCES auth.users(id) ON DELETE SET NULL,
    execution_result jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    decided_at timestamptz,
    executed_at timestamptz
);

CREATE INDEX IF NOT EXISTS approvals_user_status_created_idx
    ON public.approvals(user_id, status, created_at DESC);

CREATE TABLE IF NOT EXISTS public.approval_events (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    approval_id uuid NOT NULL REFERENCES public.approvals(id) ON DELETE CASCADE,
    event_type text NOT NULL,
    actor_user_id uuid REFERENCES auth.users(id) ON DELETE SET NULL,
    details jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS approval_events_approval_created_idx
    ON public.approval_events(approval_id, created_at);

CREATE TABLE IF NOT EXISTS public.ai_conversations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    agent text NOT NULL CHECK (agent IN ('central_assistant', 'financial_advisor', 'website_operations')),
    title text NOT NULL DEFAULT 'New conversation',
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ai_conversations_user_updated_idx
    ON public.ai_conversations(user_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS public.ai_messages (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    conversation_id uuid NOT NULL REFERENCES public.ai_conversations(id) ON DELETE CASCADE,
    role text NOT NULL CHECK (role IN ('user', 'assistant')),
    agent text NOT NULL CHECK (agent IN ('central_assistant', 'financial_advisor', 'website_operations')),
    content text NOT NULL CHECK (length(content) > 0),
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ai_messages_conversation_created_idx
    ON public.ai_messages(conversation_id, created_at);

CREATE TABLE IF NOT EXISTS public.notifications (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    notification_type text NOT NULL,
    title text NOT NULL,
    message text NOT NULL,
    details jsonb NOT NULL DEFAULT '{}'::jsonb,
    dedupe_key text,
    read_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS notifications_user_unread_idx
    ON public.notifications(user_id, created_at DESC) WHERE read_at IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS notifications_user_dedupe_idx
    ON public.notifications(user_id, dedupe_key) WHERE dedupe_key IS NOT NULL;

CREATE TABLE IF NOT EXISTS public.automation_settings (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    automation_key text NOT NULL,
    enabled boolean NOT NULL DEFAULT false,
    settings jsonb NOT NULL DEFAULT '{}'::jsonb,
    schedule text,
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (user_id, automation_key)
);

CREATE TABLE IF NOT EXISTS public.automation_runs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    automation_key text NOT NULL,
    idempotency_key text,
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed', 'skipped')),
    result jsonb NOT NULL DEFAULT '{}'::jsonb,
    error_message text,
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz
);

CREATE INDEX IF NOT EXISTS automation_runs_user_started_idx
    ON public.automation_runs(user_id, started_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS automation_runs_user_idempotency_idx
    ON public.automation_runs(user_id, idempotency_key) WHERE idempotency_key IS NOT NULL;

-- The browser should never access service-role data. These policies also make
-- direct authenticated access safe if the client is later given table access.
DO $$
DECLARE
    table_name text;
BEGIN
    FOREACH table_name IN ARRAY ARRAY[
        'products', 'sales', 'purchases', 'expenses', 'suppliers', 'business_requests', 'activity_logs',
        'website_configs', 'enquiries', 'inventory_movements', 'approvals',
        'approval_events', 'ai_conversations', 'ai_messages', 'notifications',
        'automation_settings', 'automation_runs'
    ] LOOP
        IF to_regclass(format('public.%I', table_name)) IS NOT NULL THEN
            EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', table_name);
            IF NOT EXISTS (
                SELECT 1 FROM pg_policies
                WHERE schemaname = 'public'
                  AND tablename = table_name
                  AND policyname = 'importprofit_user_scope'
            ) THEN
                EXECUTE format(
                    'CREATE POLICY importprofit_user_scope ON public.%I FOR ALL TO authenticated USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id)',
                    table_name
                );
            END IF;
        END IF;
    END LOOP;
END $$;

-- Stock-changing operations are transactions: a failed sale or purchase does
-- not leave the ledger and the product quantity out of sync.
CREATE OR REPLACE FUNCTION public.record_importprofit_sale(
    p_user_id uuid,
    p_product_id uuid,
    p_quantity integer,
    p_unit_price numeric,
    p_sale_date timestamptz DEFAULT now()
) RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    current_stock integer;
    cost_basis numeric(14, 2);
    sale_id uuid;
    total numeric(14, 2);
    gross numeric(14, 2);
BEGIN
    IF p_quantity <= 0 OR p_unit_price < 0 THEN
        RAISE EXCEPTION 'Quantity must be positive and price cannot be negative';
    END IF;

    SELECT stock_quantity,
           COALESCE(landed_cost_per_unit, purchase_cost)
      INTO current_stock, cost_basis
      FROM public.products
     WHERE id = p_product_id AND user_id = p_user_id AND archived_at IS NULL
     FOR UPDATE;

    IF NOT FOUND THEN RAISE EXCEPTION 'Product not found'; END IF;
    IF current_stock < p_quantity THEN RAISE EXCEPTION 'Insufficient stock'; END IF;

    total := round(p_unit_price * p_quantity, 2);
    gross := CASE WHEN cost_basis IS NULL THEN NULL
                  ELSE round(total - cost_basis * p_quantity, 2) END;

    INSERT INTO public.sales (
        user_id, product_id, quantity, unit_price, total_amount, sale_date,
        unit_cost_snapshot, gross_profit
    ) VALUES (
        p_user_id, p_product_id, p_quantity, p_unit_price, total,
        COALESCE(p_sale_date, now()), cost_basis, gross
    ) RETURNING id INTO sale_id;

    UPDATE public.products
       SET stock_quantity = current_stock - p_quantity
     WHERE id = p_product_id AND user_id = p_user_id;

    INSERT INTO public.inventory_movements (
        user_id, product_id, movement_type, quantity_delta, unit_cost,
        reference_type, reference_id
    ) VALUES (
        p_user_id, p_product_id, 'sale', -p_quantity, cost_basis,
        'sale', sale_id
    );

    INSERT INTO public.activity_logs (user_id, action, details)
    VALUES (p_user_id, 'sale_recorded', jsonb_build_object('sale_id', sale_id));

    RETURN jsonb_build_object(
        'id', sale_id, 'total_amount', total,
        'unit_cost_snapshot', cost_basis, 'gross_profit', gross,
        'stock_quantity', current_stock - p_quantity
    );
END;
$$;

CREATE OR REPLACE FUNCTION public.record_importprofit_purchase(
    p_user_id uuid,
    p_product_id uuid,
    p_quantity integer,
    p_purchase_cost numeric,
    p_shipping_cost numeric DEFAULT 0,
    p_customs_cost numeric DEFAULT 0,
    p_other_costs numeric DEFAULT 0,
    p_supplier text DEFAULT '',
    p_purchase_date timestamptz DEFAULT now()
) RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    current_stock integer;
    previous_cost numeric(14, 2);
    batch_cost numeric(14, 2);
    weighted_cost numeric(14, 2);
    purchase_id uuid;
BEGIN
    IF p_quantity <= 0 OR p_purchase_cost < 0 OR p_shipping_cost < 0
       OR p_customs_cost < 0 OR p_other_costs < 0 THEN
        RAISE EXCEPTION 'Quantity must be positive and costs cannot be negative';
    END IF;

    SELECT stock_quantity,
           COALESCE(landed_cost_per_unit, purchase_cost)
      INTO current_stock, previous_cost
      FROM public.products
     WHERE id = p_product_id AND user_id = p_user_id AND archived_at IS NULL
     FOR UPDATE;

    IF NOT FOUND THEN RAISE EXCEPTION 'Product not found'; END IF;

    batch_cost := round(
        (p_purchase_cost + p_shipping_cost + p_customs_cost + p_other_costs)
        / p_quantity, 2
    );
    weighted_cost := CASE
        WHEN current_stock <= 0 THEN batch_cost
        WHEN previous_cost IS NULL THEN NULL
        ELSE round((previous_cost * current_stock + batch_cost * p_quantity)
                   / (current_stock + p_quantity), 2)
    END;

    INSERT INTO public.purchases (
        user_id, product_id, supplier, quantity, purchase_cost, shipping_cost,
        customs_cost, other_costs, purchase_date, landed_cost_per_unit
    ) VALUES (
        p_user_id, p_product_id, COALESCE(p_supplier, ''), p_quantity,
        p_purchase_cost, p_shipping_cost, p_customs_cost, p_other_costs,
        COALESCE(p_purchase_date, now()), batch_cost
    ) RETURNING id INTO purchase_id;

    UPDATE public.products
       SET stock_quantity = current_stock + p_quantity,
           landed_cost_per_unit = weighted_cost
     WHERE id = p_product_id AND user_id = p_user_id;

    INSERT INTO public.inventory_movements (
        user_id, product_id, movement_type, quantity_delta, unit_cost,
        reference_type, reference_id
    ) VALUES (
        p_user_id, p_product_id, 'purchase', p_quantity, batch_cost,
        'purchase', purchase_id
    );

    INSERT INTO public.activity_logs (user_id, action, details)
    VALUES (p_user_id, 'purchase_recorded', jsonb_build_object('purchase_id', purchase_id));

    RETURN jsonb_build_object(
        'id', purchase_id, 'landed_cost_per_unit', batch_cost,
        'weighted_cost_per_unit', weighted_cost,
        'stock_quantity', current_stock + p_quantity
    );
END;
$$;

-- Idempotency wrappers make retried sale and purchase POSTs safe without
-- changing the existing transaction functions used by older installations.
CREATE OR REPLACE FUNCTION public.record_importprofit_sale_v2(
    p_user_id uuid,
    p_product_id uuid,
    p_quantity integer,
    p_unit_price numeric,
    p_sale_date timestamptz,
    p_idempotency_key uuid
) RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    request_hash text;
    saved_type text;
    saved_hash text;
    saved_response jsonb;
    sale_response jsonb;
BEGIN
    request_hash := md5(jsonb_build_object(
        'product_id', p_product_id, 'quantity', p_quantity,
        'unit_price', p_unit_price, 'sale_date', p_sale_date
    )::text);
    PERFORM pg_advisory_xact_lock(hashtextextended(
        p_user_id::text || ':' || p_idempotency_key::text, 0
    ));
    SELECT request_type, payload_hash, response
      INTO saved_type, saved_hash, saved_response
      FROM public.business_requests
     WHERE user_id = p_user_id AND idempotency_key = p_idempotency_key;
    IF FOUND THEN
        IF saved_type <> 'sale' OR saved_hash <> request_hash THEN
            RAISE EXCEPTION 'Idempotency key reused for a different request';
        END IF;
        RETURN saved_response || jsonb_build_object('duplicate_request', true);
    END IF;

    sale_response := public.record_importprofit_sale(
        p_user_id, p_product_id, p_quantity, p_unit_price, p_sale_date
    );
    INSERT INTO public.business_requests (
        user_id, idempotency_key, request_type, payload_hash, response
    ) VALUES (p_user_id, p_idempotency_key, 'sale', request_hash, sale_response);
    RETURN sale_response;
END;
$$;

CREATE OR REPLACE FUNCTION public.record_importprofit_purchase_v2(
    p_user_id uuid,
    p_product_id uuid,
    p_quantity integer,
    p_purchase_cost numeric,
    p_shipping_cost numeric,
    p_customs_cost numeric,
    p_other_costs numeric,
    p_supplier text,
    p_purchase_date timestamptz,
    p_idempotency_key uuid
) RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    request_hash text;
    saved_type text;
    saved_hash text;
    saved_response jsonb;
    purchase_response jsonb;
BEGIN
    request_hash := md5(jsonb_build_object(
        'product_id', p_product_id, 'quantity', p_quantity,
        'purchase_cost', p_purchase_cost, 'shipping_cost', p_shipping_cost,
        'customs_cost', p_customs_cost, 'other_costs', p_other_costs,
        'supplier', COALESCE(p_supplier, ''), 'purchase_date', p_purchase_date
    )::text);
    PERFORM pg_advisory_xact_lock(hashtextextended(
        p_user_id::text || ':' || p_idempotency_key::text, 0
    ));
    SELECT request_type, payload_hash, response
      INTO saved_type, saved_hash, saved_response
      FROM public.business_requests
     WHERE user_id = p_user_id AND idempotency_key = p_idempotency_key;
    IF FOUND THEN
        IF saved_type <> 'purchase' OR saved_hash <> request_hash THEN
            RAISE EXCEPTION 'Idempotency key reused for a different request';
        END IF;
        RETURN saved_response || jsonb_build_object('duplicate_request', true);
    END IF;

    purchase_response := public.record_importprofit_purchase(
        p_user_id, p_product_id, p_quantity, p_purchase_cost,
        p_shipping_cost, p_customs_cost, p_other_costs,
        COALESCE(p_supplier, ''), p_purchase_date
    );
    INSERT INTO public.business_requests (
        user_id, idempotency_key, request_type, payload_hash, response
    ) VALUES (p_user_id, p_idempotency_key, 'purchase', request_hash, purchase_response);
    RETURN purchase_response;
END;
$$;

-- Keep manual stock edits and inventory movements in the same transaction.
CREATE OR REPLACE FUNCTION public.update_importprofit_product(
    p_user_id uuid,
    p_product_id uuid,
    p_updates jsonb
) RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    previous_product public.products;
    updated_product public.products;
    stock_delta integer;
BEGIN
    SELECT * INTO previous_product
      FROM public.products
     WHERE id = p_product_id AND user_id = p_user_id AND archived_at IS NULL
     FOR UPDATE;

    IF NOT FOUND THEN RAISE EXCEPTION 'Product not found'; END IF;

    updated_product := jsonb_populate_record(previous_product, COALESCE(p_updates, '{}'::jsonb));
    IF updated_product.stock_quantity IS NULL OR updated_product.stock_quantity < 0 THEN
        RAISE EXCEPTION 'Stock quantity cannot be negative';
    END IF;

    UPDATE public.products
       SET name = updated_product.name,
           sku = updated_product.sku,
           category = updated_product.category,
           description = updated_product.description,
           supplier = updated_product.supplier,
           purchase_cost = updated_product.purchase_cost,
           shipping_cost = updated_product.shipping_cost,
           customs_cost = updated_product.customs_cost,
           other_costs = updated_product.other_costs,
           selling_price = updated_product.selling_price,
           stock_quantity = updated_product.stock_quantity
     WHERE id = p_product_id AND user_id = p_user_id
     RETURNING * INTO updated_product;

    stock_delta := updated_product.stock_quantity - previous_product.stock_quantity;
    IF stock_delta <> 0 THEN
        INSERT INTO public.inventory_movements (
            user_id, product_id, movement_type, quantity_delta, unit_cost,
            reference_type, note
        ) VALUES (
            p_user_id, p_product_id, 'adjustment', stock_delta,
            COALESCE(updated_product.landed_cost_per_unit, updated_product.purchase_cost),
            'product_adjustment', 'Manual stock adjustment'
        );

        INSERT INTO public.activity_logs (user_id, action, details)
        VALUES (p_user_id, 'inventory_adjusted', jsonb_build_object(
            'product_id', p_product_id, 'previous_quantity', previous_product.stock_quantity,
            'new_quantity', updated_product.stock_quantity
        ));
    END IF;

    RETURN to_jsonb(updated_product);
END;
$$;

-- Keep approval status, event history, and activity records atomic.
CREATE OR REPLACE FUNCTION public.create_importprofit_approval(
    p_user_id uuid,
    p_action text,
    p_details jsonb DEFAULT '{}'::jsonb
) RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    created_approval public.approvals;
BEGIN
    IF p_action IS NULL OR length(trim(p_action)) NOT BETWEEN 1 AND 200 THEN
        RAISE EXCEPTION 'Action must contain between 1 and 200 characters';
    END IF;

    INSERT INTO public.approvals (
        user_id, requested_by, action, details, status
    ) VALUES (
        p_user_id, p_user_id, trim(p_action), COALESCE(p_details, '{}'::jsonb), 'pending'
    ) RETURNING * INTO created_approval;

    INSERT INTO public.approval_events (
        user_id, approval_id, event_type, actor_user_id, details
    ) VALUES (
        p_user_id, created_approval.id, 'requested', p_user_id,
        jsonb_build_object('action', created_approval.action)
    );

    INSERT INTO public.activity_logs (user_id, action, details)
    VALUES (p_user_id, 'approval_requested', jsonb_build_object(
        'approval_id', created_approval.id, 'action', created_approval.action
    ));

    RETURN to_jsonb(created_approval);
END;
$$;

CREATE OR REPLACE FUNCTION public.decide_importprofit_approval(
    p_user_id uuid,
    p_approval_id uuid,
    p_status text
) RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    decided_approval public.approvals;
    target_product_id uuid;
BEGIN
    IF p_status NOT IN ('approved', 'rejected') THEN
        RAISE EXCEPTION 'Status must be approved or rejected';
    END IF;

    UPDATE public.approvals
       SET status = p_status, decided_by = p_user_id, decided_at = now()
     WHERE id = p_approval_id AND user_id = p_user_id AND status = 'pending'
     RETURNING * INTO decided_approval;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Pending approval not found';
    END IF;

    IF p_status = 'rejected' THEN
        UPDATE public.approvals
           SET execution_status = 'not_applicable'
         WHERE id = p_approval_id AND user_id = p_user_id
         RETURNING * INTO decided_approval;
    ELSIF decided_approval.action = 'archive_product' THEN
        BEGIN
            target_product_id := (decided_approval.details->>'product_id')::uuid;
        EXCEPTION WHEN OTHERS THEN
            RAISE EXCEPTION 'The product archive request is invalid';
        END;

        UPDATE public.products
           SET archived_at = now()
         WHERE id = target_product_id
           AND user_id = p_user_id
           AND archived_at IS NULL
           AND stock_quantity = 0;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'The product must have zero stock and be active before archiving';
        END IF;

        UPDATE public.approvals
           SET execution_status = 'succeeded',
               execution_result = jsonb_build_object(
                   'product_id', target_product_id, 'result', 'archived'
               ),
               executed_at = now()
         WHERE id = p_approval_id AND user_id = p_user_id
         RETURNING * INTO decided_approval;

        INSERT INTO public.activity_logs (user_id, action, details)
        VALUES (p_user_id, 'product_archived', jsonb_build_object(
            'product_id', target_product_id, 'approval_id', p_approval_id
        ));
    ELSE
        UPDATE public.approvals
           SET execution_status = 'not_applicable'
         WHERE id = p_approval_id AND user_id = p_user_id
         RETURNING * INTO decided_approval;
    END IF;

    INSERT INTO public.approval_events (
        user_id, approval_id, event_type, actor_user_id, details
    ) VALUES (
        p_user_id, p_approval_id, p_status, p_user_id, '{}'::jsonb
    );

    INSERT INTO public.activity_logs (user_id, action, details)
    VALUES (p_user_id, 'approval_' || p_status, jsonb_build_object(
        'approval_id', p_approval_id
    ));

    RETURN to_jsonb(decided_approval);
END;
$$;

REVOKE ALL ON FUNCTION public.capture_importprofit_opening_stock()
    FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.record_importprofit_sale(uuid, uuid, integer, numeric, timestamptz)
    FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.record_importprofit_purchase(uuid, uuid, integer, numeric, numeric, numeric, numeric, text, timestamptz)
    FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.record_importprofit_sale_v2(uuid, uuid, integer, numeric, timestamptz, uuid)
    FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.record_importprofit_purchase_v2(uuid, uuid, integer, numeric, numeric, numeric, numeric, text, timestamptz, uuid)
    FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.create_importprofit_approval(uuid, text, jsonb)
    FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.decide_importprofit_approval(uuid, uuid, text)
    FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.update_importprofit_product(uuid, uuid, jsonb)
    FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.record_importprofit_sale(uuid, uuid, integer, numeric, timestamptz)
    TO service_role;
GRANT EXECUTE ON FUNCTION public.record_importprofit_purchase(uuid, uuid, integer, numeric, numeric, numeric, numeric, text, timestamptz)
    TO service_role;
GRANT EXECUTE ON FUNCTION public.record_importprofit_sale_v2(uuid, uuid, integer, numeric, timestamptz, uuid)
    TO service_role;
GRANT EXECUTE ON FUNCTION public.record_importprofit_purchase_v2(uuid, uuid, integer, numeric, numeric, numeric, numeric, text, timestamptz, uuid)
    TO service_role;
GRANT EXECUTE ON FUNCTION public.create_importprofit_approval(uuid, text, jsonb)
    TO service_role;
GRANT EXECUTE ON FUNCTION public.decide_importprofit_approval(uuid, uuid, text)
    TO service_role;
GRANT EXECUTE ON FUNCTION public.update_importprofit_product(uuid, uuid, jsonb)
    TO service_role;

COMMIT;
