CREATE TYPE public.order_status AS ENUM ('new', 'paid', 'shipped');
CREATE TABLE public.customers (
    id bigint NOT NULL,
    email text NOT NULL,
    full_name character varying(200) DEFAULT ''::character varying NOT NULL,
    tags text[] DEFAULT '{}'::text[],
    profile jsonb DEFAULT '{}'::jsonb NOT NULL,
    active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    ext_id uuid DEFAULT gen_random_uuid() NOT NULL
);
CREATE SEQUENCE public.customers_id_seq START WITH 1 INCREMENT BY 1 NO MINVALUE NO MAXVALUE CACHE 1;
ALTER TABLE ONLY public.customers ALTER COLUMN id SET DEFAULT nextval('public.customers_id_seq'::regclass);
CREATE TABLE public.orders (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    customer_id bigint NOT NULL REFERENCES public.customers(id) ON DELETE CASCADE,
    status public.order_status DEFAULT 'new'::public.order_status NOT NULL,
    total numeric(12,2) CHECK (total >= 0),
    note text,
    CONSTRAINT orders_status_check CHECK ((status = ANY (ARRAY['new'::public.order_status, 'paid'::public.order_status, 'shipped'::public.order_status])))
);
ALTER TABLE ONLY public.customers ADD CONSTRAINT customers_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.customers ADD CONSTRAINT customers_email_key UNIQUE (email);
CREATE INDEX orders_status_idx ON public.orders USING btree (status, id DESC);
CREATE INDEX customers_lower_email ON public.customers USING btree (lower(email));
CREATE INDEX customers_profile_gin ON public.customers USING gin (profile);
CREATE FUNCTION public.f() RETURNS integer LANGUAGE sql AS $$ SELECT 1; $$;
